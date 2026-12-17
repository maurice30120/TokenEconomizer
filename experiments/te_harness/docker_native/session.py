"""One real Vibe session in a container, with the bounded completion gate of design D4.

The order is the ticket: build the image from static pins and the latest-channel CLI, start the
provider on the run's own network, start the session container with the state and Vibe homes
bind-mounted, prove the prerequisites
*inside* the container, run the real CLI, then wait -- bounded -- for the fold, the save, the
export and the fold's own last write. Only then are containers removed; on expiry the state and
diagnostics are kept, an `incomplete.json` says what did not arrive, and the run fails.

Two container facts shape this module, and the first one was a failure first:

* the CLI runs host hooks and the session-end fold as background tasks
  (`vibe.app_server._host_hooks.HostHooks.fire`), so the container has to outlive the CLI: the
  container is started detached and the CLI is `docker exec`-ed into it, so a fold spawned at
  `session_end` still has a container to run in. Removing the container with the CLI would drop
  it, which is the "folded nothing, reported success" failure D3/R4 names.
* the plugin's install must be in the mounted `$VIBE_HOME`, not only in the image's layer: a
  bind mount shadows the image's `/vibe`. `image.seed_plugin_install` copies it across, and
  `require_plugin_install` proves it is there.

Nothing here reads the CLI's stdout to decide the session outcome: the version label is evidence
only; the session id comes from the plugin's own record, and the gate reads files.
"""
import importlib.util
import json
import os
import pathlib
import shutil
import time

from . import export as export_mod
from . import image as image_mod
from .pins import NativeRefusal
from .provider import Provider

DEADLINE_ENV = "TE_NATIVE_DEADLINE"
DEFAULT_DEADLINE = 900.0
KEEP_ENV = "TE_NATIVE_KEEP"
# The CLI's own export directory inside the container; each session gets its own.
EXPORT_DIR = "session-1"
PROMPT = "Read pkg/alpha.py and tell me what it holds"
DOCKER_BIN_ENV = "TE_DOCKER_BIN"

# What each arrival of the completion gate names, so `incomplete.json` and the refusal say
# which record is missing rather than which short key is false (#152). The fourth one is the
# fold's own last write: `fold_locked` writes `folded.json` FIRST and marks the session record
# folded after it, so the marker alone is the window the gate must not settle on.
ARRIVALS = {
    "fold": "the fold's marker, folded.json",
    "save": "the fold's ledger row with usage, ledger.jsonl",
    "export": "the CLI's own export, export.json and session/",
    "session": "the fold's last write, sessions/<session_id>.json marked folded",
}

# The plugin's settings this lane runs under: Code Memory on -- the read-time capture is a
# Code Memory-lane record -- and nothing else set, so the micro-skills cadence and the guard keep
# the product defaults (design D7: a cadence is attested, never lowered).
NATIVE_SETTINGS = {"TE_CODE_MEMORY": "on"}
# No keyring in a container: the scripted provider asks for no credential, and the CLI's own
# keyring probe would otherwise wait on a D-Bus that is not there.
CONTAINER_ENV = {"VIBE_TEST_DISABLE_KEYRING": "1"}


def deadline_from_env(env=None):
    env = os.environ if env is None else env
    raw = (env.get(DEADLINE_ENV) or "").strip()
    if not raw:
        return DEFAULT_DEADLINE
    try:
        value = float(raw)
    except ValueError:
        raise NativeRefusal(f"{DEADLINE_ENV}={raw!r} is not a number of seconds",
                            code="bad-deadline")
    if value <= 0:
        raise NativeRefusal(f"{DEADLINE_ENV}={value} must be positive", code="bad-deadline")
    return value


def stable_cli_version(label):
    """One stable `vibe X.Y.Z` label, or a `no-version` refusal for run evidence."""
    from te_harness.vibe import stable_version

    try:
        return stable_version(label)
    except RuntimeError as error:
        raise NativeRefusal(f"no-version: {error}", code="no-version") from error


def stable_cli_core(label):
    """The normalized `vibe X.Y.Z` core, without parenthetical build metadata."""
    from te_harness.vibe import version_core

    try:
        return version_core(label)
    except RuntimeError as error:
        raise NativeRefusal(f"no-version: {error}", code="no-version") from error


def _vibe_local(root=None):
    """The host driver's scripted-provider kit, imported rather than copied.

    `tests/drivers/vibe_local.py` already owns `write_vibe_config`, `texts_of` and the deltas;
    this lane reuses them (and the provider server imports the same file in the container), so
    there is one description of what a scripted provider is.
    """
    root = root or image_mod.checkout_root()
    path = os.path.join(root, "tests", "drivers", "vibe_local.py")
    spec = importlib.util.spec_from_file_location("te_docker_native_kit", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def write_config(pins, run_dir, root=None, vibe=None):
    """The isolated Vibe config, with the one line that names the endpoint moved.

    `write_vibe_config` writes the loopback URL a host pilot uses; inside a container that
    address is the container itself, so the api_base is rewritten to the provider's name on
    the run's network (`te_harness/vibe.api_base` is the seam this mirrors).
    """
    kit = _vibe_local(root)
    home = vibe or os.path.join(run_dir, "vibe")
    os.makedirs(home, exist_ok=True)
    kit.write_vibe_config(pathlib.Path(home), pins.provider_port)
    path = os.path.join(home, "config.toml")
    with open(path, encoding="utf-8") as stream:
        text = stream.read()
    loopback = f"http://127.0.0.1:{pins.provider_port}/v1"
    if loopback not in text:
        raise NativeRefusal(f"the kit's config no longer names {loopback}; the Docker lane "
                            f"rewrites that line and will not guess", code="config-shape")
    with open(path, "w", encoding="utf-8") as stream:
        stream.write(text.replace(loopback, pins.api_base))
    return path


class NativeSession:
    """One session container, one provider, one completion gate."""

    def __init__(self, pins, run_dir, repo, prompt=PROMPT, script=None, binary=None,
                 root=None, image=None, install=None, deadline=None, log=print,
                 state_dir=None, vibe_dir=None, env=None, slug=None, workspace=None,
                 cli_args=None, check_cli_version=None):
        self.pins = pins
        self.run_dir = os.path.abspath(run_dir)
        self.repo = os.path.abspath(repo)
        # Where this session keeps its native homes and what else it is told. A lone run
        # keeps both inside its own directory (the default, unchanged); a Series (#141,
        # design D3) mounts the one state and Vibe home all of its containers share, so the
        # fold that reads `$VIBE_HOME` from `sessions/<sid>.json` finds it in the next
        # container too, and the Code Memory stock is the same stock.
        self._state_dir = os.path.abspath(state_dir) if state_dir else ""
        self._vibe_dir = os.path.abspath(vibe_dir) if vibe_dir else ""
        self.env = dict(env or {})
        # A workspace mounted at the SAME absolute path it has on the host (#146): the tree a
        # Web-Bench attempt is attested against is then the tree the agent edited, and the
        # `origin_directory` a transcript records is the path the harness attested -- the one
        # check (`code_memory_stage._validate_vibe_transcript`) that says a session belongs to
        # its attempt. `cli_args` is the benchmark lane's own mask (max turns, disabled tools).
        self.workspace = os.path.abspath(workspace) if workspace else ""
        self.cli_args = [str(a) for a in (cli_args or [])]
        self.prompt = prompt
        self.script = script
        self.binary = binary or os.environ.get(DOCKER_BIN_ENV) or "docker"
        self.root = root
        self.image = image
        self.cli_version = None
        self.check_cli_version = check_cli_version
        # A caller-supplied plugin install, instead of the image's own: a Series may pin the
        # bundle it was qualified with, and a test proves the missing-hook refusal through the
        # public path this way. The default -- seed from the image -- is the lane's own.
        self.install = install
        self.deadline = deadline if deadline is not None else deadline_from_env()
        self.log = log
        # The docker names of this session: its own directory's name unless a Series names
        # it, because two Series may run sessions of the same label on one daemon.
        self.run_id = _slug(slug or os.path.basename(self.run_dir))
        self.network = f"te-{self.run_id}"[:63]
        self.name = f"te-{self.run_id}-session"[:63]
        self.provider = None
        self.export = None
        self.incomplete = None

    # -- paths ----------------------------------------------------------------------------
    @property
    def state_dir(self):
        return self._state_dir or os.path.join(self.run_dir, "state")

    @property
    def vibe_dir(self):
        return self._vibe_dir or os.path.join(self.run_dir, "vibe")

    @property
    def exports_dir(self):
        return os.path.join(self.run_dir, "exports")

    @property
    def workdir(self):
        """Where the CLI runs: the attempt's workspace when one is mounted, else the checkout."""
        return self.workspace or self.pins.repo

    def docker(self, args, check=True, timeout=900):
        return image_mod.docker(args, binary=self.binary, check=check, timeout=timeout)

    # -- the run --------------------------------------------------------------------------
    def run(self):
        """Run the session and return its `Export`. Raises `NativeRefusal` on a refusal."""
        image_mod.require_docker(self.binary)
        self.image = self.image or image_mod.build_image(self.pins, self.run_dir,
                                                        binary=self.binary, root=self.root,
                                                        log=self.log)
        install = self.plugin_install()
        image_mod.require_plugin_install(install)
        image_mod.require_hooks(install)
        for path in (self.state_dir, self.vibe_dir, self.exports_dir):
            os.makedirs(path, exist_ok=True)
        write_config(self.pins, self.run_dir, root=self.root, vibe=self.vibe_dir)
        self._network_up()
        try:
            self.provider = Provider(self.pins, self.image, self.run_dir, self.network,
                                     script=self.script, binary=self.binary, root=self.root,
                                     name=f"te-{self.run_id}-provider")
            self.provider.start()
            self.log(f"provider {self.provider.name} answering on {self.pins.api_base}")
            self._start_session_container()
            self._preflight()
            self.cli_version = self.read_cli_version()
            if self.check_cli_version:
                self.check_cli_version(self.cli_version)
            session_id = self._run_cli()
            self._gate(session_id)
            self.export = export_mod.Export(self.pins, self.run_dir, session_id,
                                            state=self.state_dir, vibe=self.vibe_dir,
                                            cli_version=self.cli_version)
            # Design D7: the effective values are read back and recorded, never assumed.
            self.export.plugin_config = self.read_plugin_config()
            export_mod.require_native_trace(self.pins, self.run_dir, session_id,
                                            state=self.state_dir, vibe=self.vibe_dir)
            self.export.write()
            self.log(f"session {session_id} folded, saved and exported")
            return self.export
        finally:
            self.finish()

    def finish(self):
        """Remove the containers and the network, unless the run is kept for post-mortem."""
        keep = os.environ.get(KEEP_ENV) == "1" or self.incomplete is not None
        if self.provider is not None:
            if not keep:
                self.provider.stop()
            else:
                self.log(f"keeping {self.provider.name} ({KEEP_ENV}=1 or incomplete)")
        if not keep:
            self.docker(["rm", "-f", self.name], check=False, timeout=300)
            self.docker(["network", "rm", self.network], check=False, timeout=300)

    def plugin_install(self):
        """The plugin install the run will mount: the image's, or the one a caller pinned."""
        if not self.install:
            return image_mod.seed_plugin_install(self.image, self.pins, self.run_dir,
                                                 binary=self.binary, vibe=self.vibe_dir)
        target = os.path.join(self.vibe_dir, "plugins", "tokeneconomizer")
        if os.path.abspath(self.install) == os.path.abspath(target):
            return target            # already the mounted install: nothing to copy over it
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.isdir(target):
            shutil.rmtree(target)
        shutil.copytree(self.install, target)
        return target

    # -- steps ----------------------------------------------------------------------------
    def _network_up(self):
        """The per-run user-defined network (design D2): `te-<run_id>`."""
        self.docker(["network", "rm", self.network], check=False, timeout=120)
        self.docker(["network", "create", self.network], timeout=300)

    def container_env(self):
        """The session container's environment: the pins' paths, and the one switch."""
        env = {"HOME": "/home/agent", "VIBE_HOME": self.pins.vibe_home,
               "TOKENECONOMIZER_HOME": self.pins.state_home,
               "TE_VIBE_API_BASE": self.pins.api_base}
        env.update(CONTAINER_ENV)
        env.update(NATIVE_SETTINGS)
        env.update(self.env)
        return env

    def _start_session_container(self):
        os.makedirs(self.state_dir, exist_ok=True)
        args = ["run", "-d", "--name", self.name, "--network", self.network, "--entrypoint", "bash",
                "-v", f"{self.vibe_dir}:{self.pins.vibe_home}",
                "-v", f"{self.state_dir}:{self.pins.state_home}",
                "-v", f"{self.repo}:{self.pins.repo}",
                "-v", f"{self.exports_dir}:{self.pins.export}"]
        if self.workspace:
            args += ["-v", f"{self.workspace}:{self.workspace}"]
        args += ["-w", self.workdir]
        for key, value in self.container_env().items():
            args += ["-e", f"{key}={value}"]
        args += [self.image, "-lc", "sleep infinity"]
        self.docker(args, timeout=600)
        self.log(f"session container {self.name} up on {self.network}")

    def _preflight(self):
        """Prove, inside the container, the three things a run cannot assume (design D5)."""
        require_mount(self.docker, self.name, self.pins.state_home, self.state_dir)
        require_mount(self.docker, self.name, self.pins.vibe_home, self.vibe_dir)
        if self.workspace:
            # The attempt's tree is mounted at its own host path (#146): a daemon that does not
            # carry it would hand the agent an EMPTY workspace and every read would fail, so it
            # is proved the same way the homes are -- a token written here and read inside.
            require_mount(self.docker, self.name, self.workspace, self.workspace)
        listing = self.docker(["exec", self.name, "test", "-f",
                               os.path.join(self.pins.plugin_dir, "plugin.json")], check=False)
        if listing.returncode != 0:
            raise NativeRefusal(f"no plugin install: {self.pins.plugin_dir}/plugin.json is not "
                                f"in the container", code="no-plugin")
        found = image_mod.hook_types(os.path.join(self.vibe_dir, "plugins", "tokeneconomizer",
                                                 "ai.mistral.vibe", "hooks.toml"))
        missing = [t for t in image_mod.HOOK_TYPES if t not in found]
        if missing:
            raise NativeRefusal(f"unregistered hooks: the install in the container lacks "
                                f"{', '.join(missing)}", code="unregistered-hooks")

    def read_cli_version(self):
        """The stable CLI label this container actually runs, read before the session starts."""
        done = self.docker(["exec", self.name, "vibe", "--version"], check=False, timeout=120)
        label = (done.stdout or "").strip()
        if done.returncode != 0 or not label:
            detail = (done.stderr or done.stdout or "no output").strip()
            raise NativeRefusal(f"no-version: `vibe --version` failed in {self.name}: "
                                f"{detail[-400:]}", code="no-version")
        return stable_cli_version(label)

    def _run_cli(self):
        before = {sid for sid, _ in export_mod.session_ids(self.pins, self.run_dir,
                                                          self.state_dir)}
        command = ["exec", "-w", self.workdir]
        for key, value in self.container_env().items():
            command += ["-e", f"{key}={value}"]
        command += [self.name, "vibe", "-p", self.prompt, "--trust", "--auto-approve",
                    "--output-dir", f"{self.pins.export}/{EXPORT_DIR}"] + self.cli_args
        started = time.time()
        done = self._invoke_cli(command)
        self.log(f"the CLI exited {done.returncode} after {time.time() - started:.1f}s")
        if done.returncode != 0:
            self._diagnostics({"cli_exit": done.returncode, "cli_stderr": done.stderr[-4000:],
                               "cli_stdout": done.stdout[-4000:]})
            raise NativeRefusal(f"the CLI exited {done.returncode}: "
                                f"{(done.stderr or done.stdout).strip()[-1200:]}",
                                code="cli-failed")
        new = [sid for sid, _ in export_mod.session_ids(self.pins, self.run_dir, self.state_dir)
               if sid not in before]
        if not new:
            self._diagnostics({"cli_exit": done.returncode})
            raise NativeRefusal("no native trace: the CLI wrote no session record for this run",
                                code="no-native-trace")
        if len(new) > 1:
            raise NativeRefusal(f"one run wrote {len(new)} session records ({', '.join(new)}); "
                                f"this lane is one conversation per run", code="many-sessions")
        return new[0]

    def _invoke_cli(self, command):
        """Keep the attempt on a CLI timeout as well as a completion-gate timeout."""
        import subprocess

        try:
            return self.docker(command, check=False, timeout=max(60, int(self.deadline)))
        except subprocess.TimeoutExpired as error:
            # Keep before collecting logs, even if diagnostics also encounter a failure.
            self.incomplete = {"phase": "cli", "deadline_s": self.deadline}
            self._diagnostics(self.incomplete)
            raise NativeRefusal(
                f"incomplete: CLI exceeded its deadline; state and diagnostics kept at "
                f"{self.run_dir}", code="incomplete") from error

    def _gate(self, session_id):
        """Design D4: fold + save + export + the fold's last write, bounded, then removal.

        Only when all four are read does a run count as finished, and only then is the
        container removed (`finish` keeps everything while `self.incomplete` is set).
        """
        deadline = time.time() + self.deadline
        seen = {}
        while time.time() < deadline:
            seen = self.arrivals(session_id)
            if all(seen.values()):
                return seen
            time.sleep(0.5)
        seen = self.arrivals(session_id)
        self.incomplete = {"session_id": session_id, "deadline_s": self.deadline,
                           "arrived": seen, "diagnostics": self.diagnostics(session_id)}
        path = os.path.join(self.run_dir, "incomplete.json")
        with open(path, "w", encoding="utf-8") as stream:
            json.dump(self.incomplete, stream, indent=2, sort_keys=True)
            stream.write("\n")
        missing = "; ".join(f"{name} ({ARRIVALS.get(name, name)})"
                            for name, ok in seen.items() if not ok)
        raise NativeRefusal(f"incomplete after {self.deadline:.0f}s: {missing} did "
                            f"not arrive; state and diagnostics kept at {self.run_dir}",
                            code="incomplete")

    def arrivals(self, session_id):
        """What the gate waits for, each read from the file that carries it.

        Four records, and the fourth is the fold's own last write (#152): `fold_locked` writes
        `folded.json` *before* it marks `sessions/<session_id>.json` folded, so a gate that
        stopped at the marker could remove the container with a write still to come. `session`
        is that write, and it is read from the record this run's own session id names -- a
        Series folds several sessions, and another one's flag answers for nothing here.
        """
        export_json = self.export_json(session_id)
        return {"fold": session_id in export_mod.folded(self.pins, self.run_dir, self.state_dir),
                "save": export_mod.used_tokens(export_mod.session_row(
                    self.pins, self.run_dir, session_id, self.state_dir)) > 0,
                "export": bool(export_json) and os.path.isdir(os.path.join(
                    self.exports_dir, EXPORT_DIR, "session")),
                "session": export_mod.session_folded(self.pins, self.run_dir, session_id,
                                                     self.state_dir)}

    def export_json(self, session_id=None):
        path = os.path.join(self.exports_dir, EXPORT_DIR, "export.json")
        try:
            with open(path, encoding="utf-8") as stream:
                document = json.load(stream)
        except (OSError, ValueError):
            return None
        if session_id is not None and document.get("session_id") not in (None, session_id):
            return None
        return document

    def read_plugin_config(self):
        """The plugin's effective settings, read back from the container before removal.

        Design D7: the cadence a run learned under is attested from the configuration the
        hooks actually read (`te config show`), so a report cannot claim the product default
        while the run used another.
        """
        command = ["exec", "-w", self.pins.repo]
        for key, value in self.container_env().items():
            command += ["-e", f"{key}={value}"]
        command += [self.name, "python3",
                    os.path.join(self.pins.plugin_dir, "scripts", "te_bootstrap.py"),
                    "cli", "config", "show"]
        done = self.docker(command, check=False, timeout=300)
        try:
            document = json.loads(done.stdout)
        except ValueError:
            return {"error": (done.stderr or done.stdout or "").strip()[-800:]}
        return document if isinstance(document, dict) else {"error": str(document)[:800]}

    # -- diagnostics ----------------------------------------------------------------------
    def diagnostics(self, session_id=None):
        """What a timeout must keep: the files, the logs and the gate's own view."""
        state = export_mod.repo_state(self.pins, self.run_dir)
        return {"session_id": session_id,
                "arrivals": self.arrivals(session_id) if session_id else {},
                "state_root": state or "",
                "state_files": _listing(state) if state else [],
                "export_dir": os.path.join(self.exports_dir, EXPORT_DIR),
                "export_files": _listing(os.path.join(self.exports_dir, EXPORT_DIR)),
                "vibe_journal": sorted(os.path.basename(p) for p in
                                       _dirs(os.path.join(self.vibe_dir, "logs", "session",
                                                          "unified"))),
                "requests": len(self.provider.requests()) if self.provider else 0,
                "provider_log": self.provider.logs()[-2000:] if self.provider else "",
                "session_log": self.docker(["logs", "--tail", "40", self.name], check=False,
                                           timeout=120).stdout[-4000:],
                }

    def _diagnostics(self, extra):
        self.incomplete = dict(extra)
        document = self.diagnostics(extra.get("session_id"))
        document.update(extra)
        self.incomplete = document
        with open(os.path.join(self.run_dir, "incomplete.json"), "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return document


def require_mount(docker_fn, container, path, host_path, token=None):
    """The state root the plugin writes is the host's directory, or a refusal (design D5/D3).

    A bind mount that the daemon does not actually carry looks exactly like a working run: the
    plugin writes into the container's own layer, the fold lands, and the host sees nothing.
    A token written here and read there is the only check that tells those apart (a `/tmp`
    run directory on a colima host fails it, which is why the default run root is in the
    checkout).
    """
    token = token or os.urandom(8).hex()
    probe = os.path.join(host_path, ".te-native-mount")
    os.makedirs(host_path, exist_ok=True)
    with open(probe, "w", encoding="utf-8") as stream:
        stream.write(token)
    inside = f"{path}/.te-native-mount"
    try:
        done = docker_fn(["exec", container, "cat", inside], check=False, timeout=120)
        seen = (done.stdout or "").strip()
    finally:
        try:
            os.remove(probe)
        except OSError:
            pass
    if done.returncode != 0 or seen != token:
        raise NativeRefusal(f"not a mount: {path} in {container} is not the host's "
                            f"{host_path} (read {seen or 'nothing'})", code="not-a-mount")
    return True


def _slug(text):
    return "".join(c if c.isalnum() or c in "-_" else "-" for c in text)[:40] or "run"


def _listing(path):
    try:
        return sorted(os.listdir(path))[:200]
    except OSError:
        return []


def _dirs(path):
    try:
        return [name for name in os.listdir(path) if os.path.isdir(os.path.join(path, name))]
    except OSError:
        return []


def run_session(pins, run_dir, repo, **kwargs):
    """Convenience: one `NativeSession`, run. Returns its `Export`."""
    return NativeSession(pins, run_dir, repo, **kwargs).run()
