#!/usr/bin/env python3
"""Vibe's native hooks, relaying the benchmark's existing guard and Code Memory."""
import json
import os
import sys

import code_memory_hook
import net_guard

#: `te_bench.code_memory_channel.PROBE`: the installer's own probe, not something a CLI sends.
#: Relayed like a tool call so a lane can prove the command it REGISTERED reaches the driver
#: -- the answer is the channel's echo, and a dead socket cannot produce it. Spelled here
#: because this script is executed loose and cannot import the harness.
PROBE = "__te_code_memory_probe__"


def answer(payload):
    if payload.get(PROBE):
        path = os.environ.get("TE_VIBE_CODE_MEMORY_SOCKET")
        if path:
            return json.loads(code_memory_hook._request(payload, path))
    if payload.get("hook_event_name") == "pre_tool":
        blocked, reason = net_guard.decide(net_guard.hook_command(payload))
        if blocked:
            log = os.environ.get(net_guard.LOG_ENV)
            if log:
                with open(log, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"command": net_guard.hook_command(payload)[:400]}) + "\n")
            return {"decision": "deny", "reason": reason}
    elif payload.get("hook_event_name") == "post_tool":
        path = os.environ.get("TE_VIBE_CODE_MEMORY_SOCKET")
        if path:
            # CodeMemoryChannel uses the shared Host.tool_call shape; Vibe spells
            # the result tool_output on the wire.
            payload = dict(payload, tool_response=payload.get("tool_output"))
            if payload.get("tool_error"):
                payload["error"] = payload["tool_error"]
            return json.loads(code_memory_hook._request(payload, path))
    return {}


if __name__ == "__main__":
    try:
        result = answer(json.load(sys.stdin))
    except (OSError, ValueError, TypeError, AttributeError):
        # A guard that cannot decide must stop the run, not silently permit it.
        result = {"decision": "deny", "reason": "Benchmark hook could not read this call"}
    print(json.dumps(result))
