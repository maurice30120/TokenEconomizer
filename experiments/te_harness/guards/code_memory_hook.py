#!/usr/bin/env python3
"""PostToolUse hook: relay one executed tool call to the driver's Code Memory hook.

The agent runs in its own process -- on the host in the Web-Bench lane, inside the task
container in the SWE-bench one -- but its Code Memory does not live in the agent's process: it
lives in the driver, which is the same process that folds each finished task and holds the
conversation's allowance. So the hook does not compute anything -- it carries the call to the
driver's hook and prints back what that hook answered.

Stdin is the CLI's own PostToolUse payload, verbatim. argv[1] is the driver's endpoint:
`unix:<path>` on a lane that shares the host's filesystem, `tcp:<host>:<port>` in a container
that reaches the driver through the runtime's host alias. Stdout is the answer, already in
THIS agent's shape (the driver formats it, through the plugin's own host adapter), so the CLI
appends it after the tool's result exactly as the plugin's live hook would.

EVERYTHING THAT CAN GO WRONG ANSWERS `{}` AND EXITS 0. A hook that errors is worse than no
hook: the CLI reports the failure while the agent keeps going, so the run looks wired and is
not, and the row cannot tell that apart from a call that named nothing. A dead socket, a
timeout, a malformed payload and an unreachable driver are all "nothing this call brought".

Stdlib only, like `net_guard`: this file is executed as a loose script (never imported), so
it cannot reach the harness's own imports.
"""
import json
import socket
import sys

# Seconds the hook waits for the driver. Short on purpose: a hook sits between the tool's
# result and the model's next turn, so a slow one is the agent's latency. The plugin's own
# PostToolUse waits 3 s for its session lock (plugin/hookqueue.WAITS) for the same reason.
TIMEOUT_S = 2.0
EMPTY = "{}"


def _endpoint(target):
    """(family, address) for the channel an install wrote into the hook command.

    `unix:<path>` and `tcp:<host>:<port>` are what `CodeMemoryChannel.hook_command` writes; a
    bare path is the form every earlier install used, and it is still a unix socket, so a
    settings file written yesterday keeps working after this script changes.
    """
    if target.startswith("unix:"):
        return socket.AF_UNIX, target[len("unix:"):]
    if target.startswith("tcp:"):
        host, _, port = target[len("tcp:"):].rpartition(":")
        return socket.AF_INET, (host, int(port))
    return socket.AF_UNIX, target


def _request(payload, target):
    """Ask the driver's channel about this call. Returns its raw answer, or `EMPTY`."""
    try:
        family, address = _endpoint(target)
        conn = socket.socket(family, socket.SOCK_STREAM)
        conn.settimeout(TIMEOUT_S)
        try:
            conn.connect(address)
            conn.sendall((json.dumps(payload) + "\n").encode("utf-8"))
            return _reply(conn)
        finally:
            conn.close()
    except (OSError, ValueError):
        return EMPTY


def _reply(conn):
    """One newline-terminated answer, or `EMPTY` if the driver hung up or sent nothing."""
    buf = b""
    while not buf.endswith(b"\n"):
        chunk = conn.recv(65536)
        if not chunk:
            break
        buf += chunk
    text = buf.decode("utf-8", "replace").strip()
    return text or EMPTY


def main(argv, stdin):
    if len(argv) < 2:
        return EMPTY
    raw = stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        return EMPTY
    if not isinstance(payload, dict):
        return EMPTY
    return _request(payload, argv[1])


if __name__ == "__main__":
    answer = main(sys.argv, sys.stdin)
    sys.stdout.write(answer if answer.endswith("\n") else answer + "\n")
    sys.exit(0)
