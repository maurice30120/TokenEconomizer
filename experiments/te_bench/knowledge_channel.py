"""A running agent's Knowledge hook, answered by the driver's own hook callable.

The delivery rule is Knowledge's, and Knowledge lives in the driver: the same process folds
each finished task, holds the series' state and keeps the conversation's allowance. The agent
runs in its own process, so it cannot call that rule -- it runs a `PostToolUse` hook, and the
hook has to carry the call somewhere.

This module is that somewhere, and nothing more. `KnowledgeChannel` serves one task's hook on
a private unix socket in the run directory; `te_harness/guards/knowledge_hook.py` is the
loose script the CLI executes, and it prints back whatever the channel answered. So:

  * there is ONE implementation of "what does this call bring" -- the driver's hook callable,
    the same one the offline stub runner calls and the one `knowledge_stage` computes with;
  * the payload and answer shapes are the plugin's own (`plugin/hosts.HOSTS`), not a second
    reading of each CLI's hook contract;
  * the row's counters are the channel's: a hook that never fires cannot look like one that
    fired and delivered nothing.

The socket is the only seam between the two processes, and both sides treat a broken one as
"nothing this call brought" -- never as an error the agent has to survive.
"""
import json
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import threading

from tokeneconomizer.knowledge.fold import KNOWLEDGE_HOSTS
from tokeneconomizer.plugin.hosts import HOSTS

# The one payload the channel recognises as the INSTALLER's probe rather than a call the
# agent made: it is answered without asking Knowledge and without counting, so a lane can
# prove its hook reaches this process without bending the row's counters.
PROBE = "__te_knowledge_probe__"


class KnowledgeChannel:
    """One task's Knowledge hook: a socket, the driver's hook, and what it answered.

    `after_tool` is handed straight through to the plugin's call shape
    (`after_tool(tool, args, output, *, workspace, ok)`), so the caller decides what Knowledge
    is; this class only transports the call and counts what came back.
    """

    def __init__(self, after_tool, agent, path=None):
        # Both must hold: the plugin needs an adapter to read this agent's payload and answer
        # in its shape, and Knowledge must have a delivery channel the plugin verifies. Codex
        # has the first and not the second, so an arm on it is refused here as it is at the
        # stage -- never served with a shape nothing verifies.
        if agent not in KNOWLEDGE_HOSTS or agent not in HOSTS:
            raise RuntimeError(
                f"no Knowledge delivery channel for {agent!r}: Knowledge is documented for "
                f"{', '.join(KNOWLEDGE_HOSTS)}, and this lane's hook payload and answer are "
                f"each agent's own, so a host with no adapter cannot deliver it")
        self.after_tool = after_tool
        self.host = HOSTS[agent]()
        self.path = path or default_path()
        self.calls = 0          # hook payloads answered, whatever they named
        self.chars = 0          # characters of Knowledge this task was given
        self._lock = threading.Lock()
        self._srv = None
        self._thread = None
        self._stop = threading.Event()

    # ---- the process boundary ---------------------------------------------------------------
    def start(self):
        """Bind the socket and start answering. Idempotent."""
        if self._thread is not None:
            return self
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        try:
            os.unlink(self.path)
        except OSError:
            pass
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(self.path)
        srv.listen(16)
        # A short accept timeout, so `stop` does not wait out a blocking accept. The hook
        # itself waits at most `knowledge_hook.TIMEOUT_S`, so nothing can be left hanging.
        srv.settimeout(0.2)
        self._srv = srv
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="knowledge-channel",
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
        try:
            os.unlink(self.path)
        except OSError:
            pass

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()
        return False

    def probe(self, python=None):
        """Prove the command this lane registered reaches this channel.

        Writing the settings file proves nothing: a file the CLI never reads looks exactly
        like one it does, and a hook whose interpreter or script path is wrong fails on every
        turn while the run looks wired. So the installer runs the command it just registered
        against a payload the channel answers by echoing it back -- that exact answer proves
        the script ran, its interpreter exists and the socket is answered by this channel.
        What this does NOT prove is that
        the CLI invokes the hook at all: the file, the key and the entry shape carry that,
        and they are per agent (see `webbench.knowledge_hook_entry`).
        """
        try:
            done = subprocess.run(shlex.split(self.hook_command(python or sys.executable)),
                                  input=json.dumps({PROBE: True}), capture_output=True,
                                  text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            return False
        if done.returncode != 0:
            return False
        try:
            return json.loads(done.stdout or "") == {PROBE: True}
        except ValueError:
            return False

    def hook_command(self, python):
        """The command line the agent's settings file registers.

        An ABSOLUTE script path, not a module spelling: the CLI runs the hook with the
        agent's workspace as cwd and nothing puts this repository on `sys.path` there, so
        `-m te_harness.guards.knowledge_hook` would die with ImportError on every call.
        """
        from te_harness.guards import knowledge_hook
        return " ".join(shlex.quote(part) for part in
                        (python, knowledge_hook.__file__, self.path))

    # ---- one call --------------------------------------------------------------------------
    def answer(self, payload):
        """The answer a `PostToolUse` payload gets, in this agent's own shape.

        `{}` when the call names nothing Knowledge covers -- the caller must not tell that
        apart from "no hook ran", which is why the counters live here.
        """
        if isinstance(payload, dict) and payload.get(PROBE):
            # The installer's own probe. Answered by THIS process and echoed back, so a lane
            # can tell "the hook reached the channel" from "the hook ran and got nothing" --
            # the script answers `{}` on a dead socket, which would otherwise pass as healthy.
            return {PROBE: True}
        tool, args, output, code = self.host.tool_call(payload)
        # The tree the CALL ITSELF reports, and nothing else: a host adapter's fallback (the
        # driver's own cwd) is not a statement about the attempt, and passing it as one would
        # make the driver's directory look like the tree the agent ran in. Where an attempt
        # runs is attested by the harness on both lanes this wiring serves (`knowledge_stage`,
        # ADR 0005); a payload that names no path is bound by that attestation, and on a lane
        # that attests nothing it keeps the historical rule (`workspace` unset).
        workspace = payload.get("cwd") if isinstance(payload, dict) else None
        # The hook may also pin what this call returned, while it is still what it returned
        # (`knowledge.capture`): offered BEFORE the answer, as the plugin's own hook records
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


def default_path():
    """A socket path short enough for `AF_UNIX` (104 bytes on macOS), outside the results tree.

    The run directory can nest deep enough that `<run>/knowledge.sock` overflows the limit, and
    a run directory is scanned by the aggregator: a socket file in it would be one more thing
    to explain. Removed on `stop`.
    """
    return os.path.join(tempfile.mkdtemp(prefix="te-knowledge-"), "hook.sock")
