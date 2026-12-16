#!/usr/bin/env python3
"""Prove the container Code Memory relay end to end, without paying for a task.

`te_harness.swebench` runs the agent inside the task container, so the relay that answers a
`PostToolUse` call has to cross a process boundary the unix socket cannot cross: a unix socket
bind-mounted into a container carries the path and not the socket, and every call comes back
`{}`. This lane therefore binds a loopback TCP port on the host, registers
`tcp:host.docker.internal:<port>` in the agent's own settings file, and copies the task's tree
out so the driver can verify a proof against the bytes the agent read.

WHAT THIS PROVES -- and each step is a separate failure that a row would otherwise report as
"installed":
  1. the hook script is copied into the container;
  2. an absolute interpreter is resolved inside it;
  3. the task's tree is exported and attested as this attempt's root;
  4. the entry lands in the file THIS CLI reads, under the key it spells;
  5. the REGISTERED command, read back from that file, reaches the driver from inside the
     container -- `POST /testbed/...` is answered, not `{}`;
  6. the REAL stage resolves that container path to the attested root: `stage.code_memory.workspace`
     ends up on the exported tree, which is the difference between "armed" and "delivering".
     The Code Memory BLOCK this probe returns is a stand-in (`BLOCK`): the probe seeds no
     Code Memory, so what is real here is the stage's root resolution and the wire, not a card.

WHAT IT DOES NOT PROVE: that Claude Code invokes the hook. That rests on the settings file, the
key and the entry shape, and only a live agent turn settles it.

Usage:
    python3 experiments/scripts/code_memory_docker_probe.py
    python3 experiments/scripts/code_memory_docker_probe.py --image swebench/sweb.eval.x86_64.psf_1776_requests-1142:latest
"""
import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
import uuid

from tokeneconomizer.code_memory.stage import CODE_MEMORY_HEADER

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
for path in (REPO, os.path.join(REPO, "experiments")):
    if path not in sys.path:
        sys.path.insert(0, path)

BLOCK = CODE_MEMORY_HEADER + "\n- concat() joins the arrays it is given\n"


def _run(cmd, timeout=300, check=True):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if check and p.returncode != 0:
        raise SystemExit(f"{' '.join(cmd[:3])}... -> rc={p.returncode}\n{p.stderr[-800:]}")
    return p


def _claude_payload(cwd):
    """A `PostToolUse` payload in Claude Code's own shape (see `plugin/hosts.py`)."""
    return {"hook_event_name": "PostToolUse", "session_id": "probe-1", "cwd": cwd,
            "tool_name": "Read", "tool_input": {"file_path": f"{cwd}/concat.py"},
            "tool_response": {"content": "def concat(arrays): ..."}}


class _Probe:
    """The real stage's root resolution, plus a stand-in block so the wire can be seen.

    `stage.after_tool` runs FIRST and unmodified: with an empty stock it answers "", and the
    only thing it leaves behind is `stage.code_memory.workspace` -- which is exactly the fact
    under test. The block then stands in for a card this probe does not have, so that a
    non-empty answer can be observed crossing the container boundary.
    """

    def __init__(self, stage):
        self.stage = stage

    def attest_attempt(self, **kwargs):
        return self.stage.attest_attempt(**kwargs)

    def record_capture(self, payload):
        return self.stage.record_capture(payload)

    def __call__(self, tool, tool_args=None, output="", *, workspace=None, ok=True):
        self.stage.after_tool(tool, tool_args, output, workspace=workspace, ok=ok)
        return BLOCK


def _registered_command(name, settings_path):
    """The command the settings file ACTUALLY registered, as argv.

    Read back from the container rather than rebuilt here: a probe that constructs its own
    argv proves that some command works, not that the one written for the CLI does.
    """
    raw = _run(["docker", "exec", name, "cat", settings_path]).stdout
    document = json.loads(raw or "{}")
    entries = (document.get("hooks") or {}).get("PostToolUse") or []
    commands = [hook.get("command") for entry in entries
                for hook in (entry.get("hooks") or []) if hook.get("command")]
    if not commands:
        raise SystemExit("FAIL: no PostToolUse command was registered in the settings file")
    return shlex.split(commands[-1])


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", default="python:3.12-slim",
                        help="image to run the hook in (a real SWE-bench image works too)")
    parser.add_argument("--keep", action="store_true", help="leave the container running")
    args = parser.parse_args(argv)

    from te_bench.arms import ARMS
    from te_bench.code_memory_stage import CodeMemoryStage
    from te_harness import swebench

    # A runner without construction: `__init__` probes an installed CLI, credentials and an
    # endpoint, none of which the relay depends on.
    runner = object.__new__(swebench.ClaudeSwebenchRunner)
    runner.agent = "claude"
    runner.comparative_protocol = "historical-no-plugin"

    name = f"te-code-memory-probe-{uuid.uuid4().hex[:8]}"
    run_dir = tempfile.mkdtemp(prefix="te-code-memory-probe-")
    stage = CodeMemoryStage(ARMS["code-memory-only"].cfg().code_memory, "probe", run_dir,
                           fresh=True, runner=None, agent="claude")
    probe = _Probe(stage)

    _run(["docker", "rm", "-f", name], check=False)
    print(f"[1/6] starting {args.image} as {name}")
    _run(["docker", "run", "-d", "--name", name, "--entrypoint", "bash",
          "-e", f"HOME={runner.scaffold_profile.home}", "-w", "/testbed",
          args.image, "-lc", "sleep infinity"])
    _run(["docker", "exec", name, "mkdir", "-p", runner.scaffold_profile.home])
    try:
        _run(["docker", "exec", name, "bash", "-lc",
              "mkdir -p /testbed && printf 'def concat(arrays):\\n    ...\\n' > /testbed/concat.py"])

        print("[2/6] copying the hook in, exporting the tree, registering the entry, probing")
        channel, installed = runner._open_code_memory_channel(name, probe, run_dir, "probe-task")
        if not installed:
            raise SystemExit("FAIL: the relay was not armed (the lane would have refused)")
        root = os.path.join(run_dir, runner.CODE_MEMORY_TREE)
        print(f"[3/6] the registered command answered the probe on port {channel.port}; "
              f"tree at {root}")
        if not os.path.isfile(os.path.join(root, "concat.py")):
            raise SystemExit(f"FAIL: the exported tree has no concat.py: {os.listdir(root)}")

        print("[4/6] reading the REGISTERED command back out of the agent's settings file")
        argv_hook = _registered_command(name, runner.code_memory_settings_path(name))
        print(f"      {argv_hook}")

        print("[5/6] a real PostToolUse payload, sent from inside the container")
        rc, answer = runner._container_hook(name, argv_hook,
                                            json.dumps(_claude_payload("/testbed")))
        print(f"      rc={rc} answer={answer.strip()[:200]}")
        if not answer.strip() or answer.strip() == "{}":
            raise SystemExit("FAIL: the call came back empty -- nothing was delivered")
        if channel.calls != 1 or channel.chars != len(BLOCK):
            raise SystemExit(f"FAIL: counters disagree: calls={channel.calls} "
                             f"chars={channel.chars} block={len(BLOCK)}")

        print("[6/6] the stage resolved /testbed to the attested root")
        resolved = stage.code_memory.workspace
        if resolved != os.path.realpath(root):
            raise SystemExit(f"FAIL: the stage resolved {resolved!r}, not the attested root "
                             f"{os.path.realpath(root)!r} -- a container path would deliver "
                             f"nothing while the counters climbed")
        if stage.invalid:
            raise SystemExit(f"FAIL: the stage refused the call: {stage.invalid}")
        channel.stop()
        print(json.dumps({"installed": installed, "calls": 1, "chars": len(BLOCK),
                          "registered_command": argv_hook,
                          "attested_root": os.path.realpath(root),
                          "stage_workspace": resolved,
                          "answer": json.loads(answer)}, indent=2)[:900])
        return 0
    finally:
        if not args.keep:
            _run(["docker", "rm", "-f", name], check=False)


if __name__ == "__main__":
    sys.exit(main())
