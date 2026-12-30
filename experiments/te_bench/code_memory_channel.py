"""A running agent's Code Memory hook, answered by the driver's own hook callable.

The delivery rule is Code Memory's, and Code Memory lives in the driver: the same process folds
each finished task, holds the series' state and keeps the conversation's allowance. The agent
runs in its own process, so it cannot call that rule -- it runs a `PostToolUse` hook, and the
hook has to carry the call somewhere.

This module is that somewhere, and nothing more. `CodeMemoryChannel` serves one task's hook on
a private unix socket in the run directory; `te_harness/guards/code_memory_hook.py` is the
loose script the CLI executes, and it prints back whatever the channel answered. So:

  * there is ONE implementation of "what does this call bring" -- the driver's hook callable,
    the same one the offline stub runner calls and the one `code_memory_stage` computes with;
  * the payload and answer shapes are the plugin's own (`plugin/hosts.HOSTS`), not a second
    reading of each CLI's hook contract;
  * the row's counters are the channel's: a hook that never fires cannot look like one that
    fired and delivered nothing.

That seam is one address -- a unix socket, or a loopback TCP port when the agent runs in a
container and cannot see the host's filesystem (`DOCKER_HOST_ALIAS`) -- and both sides treat a
broken one as "nothing this call brought", never as an error the agent has to survive.
"""
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import threading

from tokeneconomizer.code_memory.fold import CODE_MEMORY_HOSTS
from tokeneconomizer.plugin.hosts import HOSTS

# The one payload the channel recognises as the INSTALLER's probe rather than a call the
# agent made: it is answered without asking Code Memory and without counting, so a lane can
# prove its hook reaches this process without bending the row's counters.
PROBE = "__te_code_memory_probe__"

# The name a task container resolves to this host, for a lane whose agent runs in Docker
# (`te_harness.swebench`). It is the runtime's own alias, not a rewritten address: on Docker
# Desktop and colima it forwards to the host's loopback, so the channel below can stay bound
# to 127.0.0.1 and never listen on a routable interface.
DOCKER_HOST_ALIAS = "host.docker.internal"


class CodeMemoryChannelNotArmed(RuntimeError):
    """A task whose Code Memory relay could not be armed, refused before it is paid for.

    Not a transport error and not a row flag: it means the lane asked to deliver Code Memory
    and cannot, so under the comparative protocol (#154/#155) the task must not run. Raised
    by a runner that declares `refuses_broken_relay`.
    """

    @classmethod
    def for_task(cls, agent, where="inside its container"):
        """The refusal both lanes raise, so one sentence owns it."""
        return cls(
            f"{agent}: the Code Memory relay for this task could not be armed {where}, so this "
            f"arm would deliver nothing while the task was paid for. Refused before the "
            f"agent's CLI starts: under the comparative protocol a broken channel is a "
            f"refusal, not a row with nothing injected (#154/#155).")


class CodeMemoryChannel:
    """One task's Code Memory hook: a socket, the driver's hook, and what it answered.

    `after_tool` is handed straight through to the plugin's call shape
    (`after_tool(tool, args, output, *, workspace, ok)`), so the caller decides what Code Memory
    is; this class only transports the call and counts what came back.

    `tcp` picks the transport, and the choice is the LANE's, not a preference: a host lane
    shares the filesystem with the agent and gets a unix socket under a private directory,
    while a container lane shares no filesystem with the driver and gets a loopback TCP port.
    A unix socket bind-mounted into a container looks present and answers nothing (macOS
    virtiofs does not forward it), which is the failure this parameter exists to prevent.
    """

    def __init__(self, after_tool, agent, path=None, tcp=False, script=None, mounts=None):
        # Both must hold: the plugin needs an adapter to read this agent's payload and answer
        # in its shape, and Code Memory must have a delivery channel the plugin verifies. Codex
        # has the first and not the second, so an arm on it is refused here as it is at the
        # stage -- never served with a shape nothing verifies.
        if agent not in CODE_MEMORY_HOSTS or agent not in HOSTS:
            raise RuntimeError(
                f"no Code Memory delivery channel for {agent!r}: Code Memory is documented for "
                f"{', '.join(CODE_MEMORY_HOSTS)}, and this lane's hook payload and answer are "
                f"each agent's own, so a host with no adapter cannot deliver it")
        self.after_tool = after_tool
        self.host = HOSTS[agent]()
        self.tcp = bool(tcp)
        # The hook script AS THE AGENT'S PROCESS SEES IT. Empty means this module's own file,
        # which is right for a host lane; a container lane copies the script in and names the
        # path it copied to, because the driver's repository path does not exist in there.
        # `hook_command` and `probe` both read it, so the command that is probed is
        # byte-identical to the command that was written into the settings file.
        self.script = script
        # Where the agent's tree lives on THIS host, keyed by the path it has there. A host
        # lane needs none (the agent and the driver share a filesystem); a container lane must
        # have one, because the path a container reports (`/testbed`) is not a path this
        # process can read, and Code Memory's whole contract is verified against real bytes.
        self.mounts = {os.path.normpath(k): os.path.normpath(v)
                       for k, v in (mounts or {}).items()}
        self.path = path or default_path()
        self.port = None
        self.calls = 0          # hook payloads answered, whatever they named
        self.chars = 0          # characters of Code Memory this task was given
        self._lock = threading.Lock()
        self._srv = None
        self._thread = None
        self._stop = threading.Event()

    # ---- the entry each agent's settings file takes -----------------------------------------
    # One owner for the shape, beside the answer shape (`HOSTS`) it belongs with: a lane that
    # re-spelled it -- nested vs flat, `PostToolUse` vs `postToolUse`, string vs numeric
    # timeout -- would register a hook the CLI never fires while the probe still passed.
    HOOK_KEYS = {"claude": "PostToolUse", "copilot": "postToolUse"}

    @classmethod
    def hook_key(cls, agent):
        """The event name THIS agent spells. Unknown hosts take Claude's, which is the shape
        `CODE_MEMORY_HOSTS` documents for the rest."""
        return cls.HOOK_KEYS.get(agent, "PostToolUse")

    @staticmethod
    def hook_entry(agent, command):
        """The `PostToolUse` entry this agent's settings file takes.

        No matcher either way: Code Memory fires on Read, Grep and Edit, and the answer-key
        guard's `matcher: "Bash"` is a different question. Copilot's entry is FLAT and its
        `timeout` is a NUMBER -- given a string this CLI rejects the whole settings document
        (`hooks.postToolUse[0].timeout: timeout must be a number`), so the file loads, nothing
        is armed, and the counters read like a hook that never fired (measured on Copilot CLI
        1.0.119, `experiments/scripts/code_memory_copilot_probe.py`).
        """
        if agent == "copilot":
            return {"type": "command", "command": command, "timeout": 60}
        return {"hooks": [{"type": "command", "command": command, "timeout": "60"}]}

    # ---- the process boundary ---------------------------------------------------------------
    def start(self):
        """Bind the endpoint and start answering. Idempotent."""
        if self._thread is not None:
            return self
        if self.tcp:
            # LOOPBACK, never `0.0.0.0`: the runtime's host alias forwards to the host's own
            # loopback, so a wider bind would put a Code Memory socket on every interface the
            # machine has and buy nothing.
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", 0))
            self.port = srv.getsockname()[1]
        else:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            try:
                os.unlink(self.path)
            except OSError:
                pass
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(self.path)
        srv.listen(16)
        # A short accept timeout, so `stop` does not wait out a blocking accept. The hook
        # itself waits at most `code_memory_hook.TIMEOUT_S`, so nothing can be left hanging.
        srv.settimeout(0.2)
        self._srv = srv
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="code-memory-channel",
                                        daemon=True)
        self._thread.start()
        return self

    def stop(self):
        """Stop answering and remove the socket. Idempotent, never raises."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=5.0)
        srv, self._srv = self._srv, None
        if srv is not None:
            try:
                srv.close()
            except OSError:
                pass
        if not self.tcp:
            try:
                os.unlink(self.path)
            except OSError:
                pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False

    @property
    def target(self):
        """The address this channel is bound to, as the hook script takes it."""
        if self.tcp:
            if self.port is None:
                raise RuntimeError("the channel is not started yet: no port was bound")
            return f"tcp:127.0.0.1:{self.port}"
        return f"unix:{self.path}"

    def container_target(self, host=DOCKER_HOST_ALIAS):
        """The same channel, as an agent INSIDE a container has to name it.

        Not `target`: this channel is bound to the host's loopback, and a container reaching
        it has to resolve the host first, which is what the runtime's alias is for. Kept a
        separate method so no caller can accidentally hand a container `127.0.0.1` -- that is
        a different process's loopback, and the hook would answer `{}` forever.
        """
        if not self.tcp:
            raise RuntimeError(
                "a unix socket is not reachable from a task container: the bind mount "
                "carries the path, not the socket, and every call answers {}. Construct the "
                "channel with tcp=True for a container lane")
        if self.port is None:
            raise RuntimeError("the channel is not started yet: no port was bound")
        return f"tcp:{host}:{self.port}"

    def probe(self, python=None, target=None, run=None):
        """Prove the command this lane registered reaches this channel.

        Writing the settings file proves nothing: a file the CLI never reads looks exactly
        like one it does, and a hook whose interpreter or script path is wrong fails on every
        turn while the run looks wired. So the installer runs the command it just registered
        against a payload the channel answers by echoing it back -- that exact answer proves
        the script ran, its interpreter exists and the socket is answered by this channel.
        What this does NOT prove is that
        the CLI invokes the hook at all: the file, the key and the entry shape carry that,
        and they are per agent (see `webbench.code_memory_hook_entry`).

        `run(argv, payload)` replaces the local subprocess, for a lane whose hook can only be
        executed where the agent is (`te_harness.swebench` runs it through `docker exec`).
        The ANSWER RULE stays here, in one place: whatever executes the command, healthy means
        exit 0 and exactly the probe echo -- never "the install reported success".
        """
        argv = shlex.split(self.hook_command(python or sys.executable, target))
        payload = json.dumps({PROBE: True})
        if run is not None:
            try:
                returncode, stdout = run(argv, payload)
            except Exception:                                   # noqa: BLE001
                return False
            return returncode == 0 and _is_probe_answer(stdout)
        try:
            done = subprocess.run(argv, input=payload, capture_output=True,
                                  text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0 and _is_probe_answer(done.stdout)

    def hook_command(self, python, target=None):
        """The command line the agent's settings file registers.

        An ABSOLUTE script path, not a module spelling: the CLI runs the hook with the
        agent's workspace as cwd and nothing puts this repository on `sys.path` there, so
        `-m te_harness.guards.code_memory_hook` would die with ImportError on every call.
        """
        script = self.script
        if not script:
            from te_harness.guards import code_memory_hook
            script = code_memory_hook.__file__
        return " ".join(shlex.quote(part) for part in
                        (python, script, target or self.target))

    # ---- one call --------------------------------------------------------------------------
    def answer(self, payload):
        """The answer a `PostToolUse` payload gets, in this agent's own shape.

        `{}` when the call names nothing Code Memory covers -- the caller must not tell that
        apart from "no hook ran", which is why the counters live here.
        """
        if isinstance(payload, dict) and payload.get(PROBE):
            # The installer's own probe. Answered by THIS process and echoed back, so a lane
            # can tell "the hook reached the channel" from "the hook ran and got nothing" --
            # the script answers `{}` on a dead socket, which would otherwise pass as healthy.
            return {PROBE: True}
        # Before anything reads a path out of it: a container reports `/testbed`, which is a
        # path THIS process cannot open. Left untranslated, the stage resolves no root and
        # answers `{}` on every call while the counters climb -- the exact shape of "armed and
        # delivering nothing". Only the path-bearing fields are rewritten: a file's content is
        # never rewritten, and the answer never travels back with a host path in it.
        payload = self.expose_command(self.localise(payload))
        tool, args, output, code = self.host.tool_call(payload)
        # The tree the CALL ITSELF reports, and nothing else: a host adapter's fallback (the
        # driver's own cwd) is not a statement about the attempt, and passing it as one would
        # make the driver's directory look like the tree the agent ran in. Where an attempt
        # runs is attested by the harness on both lanes this wiring serves (`code_memory_stage`,
        # ADR 0005); a payload that names no path is bound by that attestation, and on a lane
        # that attests nothing it keeps the historical rule (`workspace` unset).
        workspace = payload.get("cwd") if isinstance(payload, dict) else None
        # The hook may also pin what this call returned, while it is still what it returned
        # (`code_memory.capture`): offered BEFORE the answer, as the plugin's own hook records
        # its captures before it decides what to inject, and skipped by a hook that has no
        # such seam (the offline stub's, and every plain callable).
        recorder = getattr(self.after_tool, "record_capture", None)
        if callable(recorder) and isinstance(payload, dict):
            try:
                recorder(payload)
            except Exception:                                       # noqa: BLE001
                pass
        with self._lock:
            self.calls += 1
            block = self.after_tool(tool, args, output, workspace=workspace,
                                    ok=code in (None, 0))
            if not block:
                return {}
            self.chars += len(block)
        return self.host.context("PostToolUse", block)

    # ---- the path the agent used, in the tree this process can read -------------------------
    # The fields a `PostToolUse` payload carries a PATH in. Deliberately a name list, not a
    # recursive rewrite: `tool_response` carries the file's CONTENT, and rewriting a path that
    # happens to appear inside it would change the bytes Code Memory is asked to verify.
    PATH_KEYS = ("cwd", "file_path", "path", "notebook_path", "glob", "pattern")
    # The result objects whose own `path` field names the file the call returned, and whose
    # `content` is the bytes Code Memory verifies: only the path is ever rewritten.
    RESULT_KEYS = ("tool_output", "tool_response")

    def expose_command(self, payload):
        """A shell call's command, offered as its input when the payload carries none.

        Mention detection reads a call's text, and the tool's input is where a command lives on
        the hosts that send one. A host that reports only its structured result would make every
        shell call nameless: the channel answers on every call, the counters climb, and nothing
        is ever delivered -- which is what a Code Memory arm measured on this lane did, over 78
        calls and one injectable stock (`#174`). The command is the call's own statement of what
        it touched; its output is left exactly as it came, never rewritten.
        """
        if not isinstance(payload, dict):
            return payload
        args = payload.get("tool_input")
        if not isinstance(args, dict):
            args = payload.get("toolArgs")
        if isinstance(args, dict) and args:
            return payload
        response = payload.get("tool_response")
        command = response.get("command") if isinstance(response, dict) else None
        if not isinstance(command, str) or not command.strip():
            return payload
        return dict(payload, tool_input={"command": command})

    def localise(self, payload):
        """`payload` with every path the AGENT named rewritten into this host's tree.

        A container lane copies the task's tree out (`te_harness.swebench`) and attests that
        copy as the attempt's root, so `/testbed/x` here has to be read as `<copy>/x`. An
        unmapped path is left exactly as it was: the stage then refuses the call, which is the
        honest outcome -- it must never resolve a path that means something else on this host.
        """
        if not self.mounts or not isinstance(payload, dict):
            return payload
        out = dict(payload)
        for key in self.PATH_KEYS:
            if isinstance(out.get(key), str):
                out[key] = self._host_path(out[key])
        for key in ("tool_input", "toolArgs"):
            # The CLI's own argument object: a dict of named arguments, per host adapter.
            if isinstance(out.get(key), dict):
                out[key] = {name: (self._host_path(value)
                                   if name in self.PATH_KEYS and isinstance(value, str)
                                   else value)
                            for name, value in out[key].items()}
        for key in self.RESULT_KEYS:
            # A RESULT may name the file it opened, beside the bytes it returned: a Vibe read's
            # structured result carries `path` next to `content`, and the capture compares the
            # two (`capture._vibe_read` refuses a payload whose argument and result name two
            # different absolute files). Only that PATH field is rewritten -- the content is the
            # bytes Code Memory verifies, and it is never touched.
            if isinstance(out.get(key), dict) and isinstance(out[key].get("path"), str):
                inner = dict(out[key])
                inner["path"] = self._host_path(inner["path"])
                out[key] = inner
        return out

    def _host_path(self, value):
        """`value` under this host's copy of the tree it names, or `value` unchanged.

        A parent component stays unchanged: normalizing it first could erase a traversal or
        symlink's meaning before the attested origin checks the path.
        """
        if os.path.pardir in value.split(os.sep):
            return value
        path = os.path.normpath(value)
        for guest, host in self.mounts.items():
            if path == guest or path.startswith(guest + os.sep):
                return host + path[len(guest):]
        return value

    # ---- internals -------------------------------------------------------------------------
    def _serve(self):
        while not self._stop.is_set():
            srv = self._srv
            if srv is None:
                return
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                try:
                    payload = json.loads(self._read(conn) or "{}")
                    answer = self.answer(payload if isinstance(payload, dict) else {})
                    conn.sendall((json.dumps(answer) + "\n").encode("utf-8"))
                except (OSError, ValueError):
                    # A hook that dies mid-call already answered `{}` on its own side; there
                    # is nobody left to tell, and one bad payload must not stop the channel.
                    continue

    @staticmethod
    def _read(conn):
        """One newline-terminated request line."""
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
        return buf.decode("utf-8", "replace").strip()


def _is_probe_answer(stdout):
    """Whether a hook's stdout is the channel's own echo. Anything else is "not armed"."""
    try:
        return json.loads(stdout or "") == {PROBE: True}
    except ValueError:
        return False


def default_path():
    """A socket path short enough for `AF_UNIX` (104 bytes on macOS), outside the results tree.

    The run directory can nest deep enough that `<run>/code_memory.sock` overflows the limit, and
    a run directory is scanned by the aggregator: a socket file in it would be one more thing
    to explain. Removed on `stop`.
    """
    return os.path.join(tempfile.mkdtemp(prefix="te-code-memory-"), "hook.sock")
