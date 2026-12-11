"""SWE-bench's comparative lane: the historical runner, no plugin, Knowledge over the socket.

Everything container-shaped comes from `te_harness.swebench` by inheritance -- the official
image, the CLI bind mount, the container's network guard, the diff and the official grader.
This module adds the three things the comparative protocol states and the historical runner
did not need:

  * it names `knowledge_after_tool` in `run_task`, so `te_bench.comparative.require_relay`
    can see the runner CALLS the hook instead of swallowing it in `**run_kwargs`;
  * it mounts the driver's Knowledge socket into the task container and registers the
    `PostToolUse` hook that carries each executed call to it, with a probe that proves the
    registration reaches the channel -- a hook that never fires cannot be told apart from a
    call that named nothing;
  * it refuses a run that would invoke the agent twice, and states the protocol on the row.

The lane has no plugin install, no `TE_KNOWLEDGE`, and no plugin hook: `plugin_learning` is
False and nothing here imports `te_harness.docker_native`.
"""
import json
import os
import shlex
import tempfile

from ..guards import knowledge_hook
from .. import swebench as historical
from te_bench import comparative
from te_bench.knowledge_channel import PROBE, KnowledgeChannel

__all__ = ["HISTORICAL_SPEC", "CONTAINER_DIR", "HOOK_SCRIPT", "RUNNERS",
           "ComparativeClaudeRunner", "build", "make_runner"]

# The spec whose historical runner this package replaces, for a comparative arm. It is the
# driver's own published harness spelling; any other spec is left to its owner, so this lane
# never steals a run from a caller that named something else.
HISTORICAL_SPEC = "te_harness.swebench:make_runner"

# Where the channel's socket directory is mounted, and where the hook script is copied. The
# script lives OUTSIDE the mount: the mount is the host's socket directory and is mounted
# read-only, so a `docker cp` into it would fail on every task.
CONTAINER_DIR = "/tmp/te-knowledge"
HOOK_SCRIPT = "/tmp/te_knowledge_hook.py"
SOCKET = f"{CONTAINER_DIR}/hook.sock"

# The agents this lane can run. Each one needs its CLI's `PostToolUse` contract spelled out
# (`knowledge_hook_entry` below), and a lane that guessed would register a hook the CLI
# ignores while every provenance field read healthy. A missing agent is a refusal, never a
# fallback: `--agent vibe` has no historical in-container runner at all -- its CLI lives in
# `te_harness.docker_native.session`, which installs the plugin.
RUNNERS = {}


def merge_program(entry):
    """Python, run INSIDE the container, that appends `entry` to `hooks.PostToolUse`.

    Same shape as `SwebenchRunnerBase._net_guard_merge_program` (Claude Code's settings.json
    and Codex's hooks.json key `hooks` by PascalCase event name), and idempotent by the hook
    script's own name, so a re-install of the same task cannot stack two relays and count
    every tool call twice.
    """
    return (
        "import json, os, sys\n"
        "p = sys.argv[1]\n"
        f"entry = json.loads({json.dumps(json.dumps(entry))})\n"
        "os.makedirs(os.path.dirname(p), exist_ok=True)\n"
        "try:\n"
        "    cur = json.load(open(p))\n"
        "except Exception:\n"
        "    cur = {}\n"
        "post = cur.setdefault('hooks', {}).setdefault('PostToolUse', [])\n"
        "if not any('te_knowledge_hook' in json.dumps(h) for h in post):\n"
        "    post.append(entry)\n"
        "json.dump(cur, open(p, 'w'), indent=2)\n"
        "print('armed')\n")


class ComparativeClaudeRunner(historical.ClaudeSwebenchRunner):
    """The historical Claude lane, without the plugin, relaying Knowledge to the driver.

    The three class attributes are the protocol's own reading of this lane, and
    `te_bench.comparative.require_protocol` checks them before the first paid task.
    """
    # The plugin is not installed, not silenced: absent (#154). The attribute is how the
    # protocol's structural refusal reads a lane it did not build itself.
    plugin_learning = False
    # One conversation per task. The trace is the proof (`attest_task`); this attribute is
    # what makes a lane that declares otherwise fail the gate early.
    retry = comparative.CONVERSATIONS_PER_TASK
    KIND = comparative.PROTOCOL

    def __init__(self, agent="claude", model=None, scaffold=None, **kwargs):
        super().__init__(agent=agent, model=model, scaffold=scaffold, **kwargs)
        self._knowledge = {}          # run_dir -> channel, for the task in flight
        self._installed = {}          # run_dir -> hook installed AND probed
        self._knowledge_mount = None  # host dir mounted at CONTAINER_DIR for the task

    # ---- what the historical runner asks the lane for -----------------------------------
    def extra_mounts(self):
        """The directory holding this task's Knowledge socket, when there is one."""
        mount = self._knowledge_mount
        return [f"{mount}:{CONTAINER_DIR}:ro"] if mount else []

    def knowledge_hook_entry(self, command):
        """Claude Code's `PostToolUse` entry: nested, no matcher, so every tool reaches it.

        Copied in shape from the historical Web-Bench lane (`webbench.knowledge_hook_entry`)
        and from the plugin's own `hooks/hooks.json`: one shape, so the comparison cannot
        differ from the product about which calls Knowledge sees.
        """
        return {"hooks": [{"type": "command", "command": command, "timeout": "60"}]}

    # ---- the task ------------------------------------------------------------------------
    def run_task(self, task, *, arm, injected, exclude_tools, run_dir_path,
                 knowledge_after_tool=None, **run_kwargs):
        """One task, one conversation, and Knowledge delivered if this arm asks for it."""
        # Before anything touches Docker: a nudge would be a second conversation (#154).
        comparative.require_single_attempt(run_kwargs)
        channel = None
        try:
            if knowledge_after_tool is not None:
                channel = KnowledgeChannel(knowledge_after_tool, self.agent,
                                           path=os.path.join(
                                               tempfile.mkdtemp(prefix="te-knowledge-"),
                                               "hook.sock")).start()
                self._knowledge[run_dir_path] = channel
                self._knowledge_mount = os.path.dirname(channel.path)
            row, saved_dir = super().run_task(
                task, arm=arm, injected=injected, exclude_tools=exclude_tools,
                run_dir_path=run_dir_path, **run_kwargs)
        finally:
            # Read before the socket is closed, and always: a task whose agent failed still
            # reports whether its relay was there, which is what makes the failure legible.
            calls = channel.calls if channel is not None else 0
            chars = channel.chars if channel is not None else 0
            installed = self._installed.pop(run_dir_path, None)
            self._knowledge_mount = None
            self._knowledge.pop(run_dir_path, None)
            if channel is not None:
                channel.stop()

        row.update(comparative.protocol_fields())
        # `retry` declared and `conversations` measured are different facts, and a report has
        # to be able to see both: the number below is the lane's claim, the one the driver
        # files comes from the trace (`te_bench.comparative.attest_task`).
        row["conversations_declared"] = self.retry
        if knowledge_after_tool is not None:
            row["knowledge_channel_installed"] = bool(installed)
            row["knowledge_after_tool_calls"] = calls
            row["knowledge_chars"] = chars
        return row, saved_dir

    def _apply_scaffold(self, name, task, run_dir_path):
        """Install the scaffold, then the Knowledge relay -- in that order, on purpose.

        `Scaffold.merge_json_file` merges one level deep, so a scaffold's `hooks` object
        replaces a list it does not know about; registering before it would let an rtk arm
        carry rtk's hooks and silently not ours. The network guard installs after this and
        appends to `PreToolUse` only, so it cannot disturb the relay.
        """
        notes, mcp_config = super()._apply_scaffold(name, task, run_dir_path)
        if run_dir_path in self._knowledge:
            self._installed[run_dir_path] = self._install_knowledge_hook(name)
        return notes, mcp_config

    # ---- the relay's installation and its proof -------------------------------------------
    def _python_in(self, name):
        """The image's own interpreter, absolute. Same resolution as the network guard."""
        probe = self._exec(name, "command -v python3 || command -v python", timeout=60)
        for line in (probe.stdout or "").split():
            if line.startswith("/"):
                return line
        return ""

    def _install_knowledge_hook(self, name):
        """Copy the hook in, register it, and PROVE the registered command answers. Never raises.

        A task whose relay failed still runs -- costing the task instead of the stream is the
        rule everywhere else here -- and its row carries `knowledge_channel_installed: false`,
        so a Knowledge cell with no channel is filterable instead of reading like a Knowledge
        cell that delivered nothing. Registration succeeding proves nothing on its own: the
        settings key, the entry shape and the interpreter are per CLI, and each can be wrong
        while the file looks right. So the probe below runs the exact command that was
        registered, against the payload the channel echoes, inside the container.
        """
        try:
            copied = historical._run(["docker", "cp", knowledge_hook.__file__,
                                      f"{name}:{HOOK_SCRIPT}"], timeout=120)
            if copied.returncode != 0:
                raise RuntimeError((copied.stderr or "")[-200:])
            python = self._python_in(name)
            if not python:
                raise RuntimeError("no python interpreter found in the image")
            command = " ".join(shlex.quote(part) for part in (python, HOOK_SCRIPT, SOCKET))
            entry = self.knowledge_hook_entry(command)
            settings = f"{self.scaffold_profile.home}/.claude/settings.json"
            program = merge_program(entry)
            armed = self._exec(
                name,
                "cat > /tmp/te_knowledge_install.py <<'TE_EOF'\n" + program + "\nTE_EOF\n"
                f"{python} /tmp/te_knowledge_install.py {settings}", timeout=60)
            if armed.returncode != 0 or "armed" not in (armed.stdout or ""):
                raise RuntimeError(((armed.stderr or "") + (armed.stdout or ""))[-200:])
            return self._probe_knowledge_hook(name, command)
        except Exception as exc:                                     # noqa: BLE001
            historical._log(
                f"{name}: Knowledge relay install FAILED "
                f"({type(exc).__name__}: {exc}) -- row carries no delivery channel")
            return False

    def _probe_knowledge_hook(self, name, command):
        """Run the registered command in the container and require the channel's echo.

        The probe payload is `te_bench.knowledge_channel.PROBE`: the channel answers it
        without calling Knowledge and without counting it, so a green probe cannot inflate
        the row's swap counters. `knowledge_hook` prints `{}` on a dead socket, so `{}` here
        means the script ran and the socket did NOT reach this process -- the failure the
        counters alone can never show.
        """
        payload = json.dumps({PROBE: True})
        done = self._exec(
            name, f"printf '%s' {shlex.quote(payload)} | {command}", timeout=60)
        try:
            answer = json.loads((done.stdout or "").strip() or "{}")
        except ValueError:
            return False
        return answer == {PROBE: True}


RUNNERS["claude"] = ComparativeClaudeRunner


def make_runner(agent=None, scaffold=None, model=None, **kwargs):
    """Factory for `--runner te_harness.comparative:make_runner`.

    Called by the driver for a comparative arm, and directly by a caller that wants the lane
    without the routing. A label with no comparative class raises: falling back to the
    plugin-native lane would file two learners under a comparative arm's name.
    """
    label = (agent or os.environ.get("TE_AGENT") or "claude").lower()
    runner_class = RUNNERS.get(label)
    if runner_class is None:
        raise RuntimeError(
            f"no comparative (no-plugin Docker) lane for --agent {label!r}; this lane has "
            f"{', '.join(sorted(RUNNERS))}. The protocol runs on the historical harness "
            f"(#154), so the plugin-native lane is not a substitute: a container that "
            f"installs the plugin learns beside the facade, and the arm would fold every "
            f"task twice. Add the CLI's `PostToolUse` contract to "
            f"`te_harness/comparative/swebench.py` to run it here.")
    return runner_class(agent=label, model=(model if model and model != "agent" else None),
                        scaffold=scaffold, **kwargs)


def build(spec, agent=None, scaffold=None, model=None, arm=None):
    """The lane for a comparative arm, or None when the requested spec is not this one's.

    `None` is the whole of the routing rule: this package replaces exactly
    `te_harness.swebench:make_runner` for the four comparative arms, and every other spec --
    the offline stub, Web-Bench's historical runner (which already relays Knowledge and
    installs nothing), another domain's harness -- keeps its own owner.
    """
    if not comparative.governs(arm):
        return None
    if spec != HISTORICAL_SPEC:
        return None
    return make_runner(agent=agent, scaffold=scaffold, model=model)
