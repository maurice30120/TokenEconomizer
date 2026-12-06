#!/usr/bin/env python3
"""Vibe's native hooks, relaying the benchmark's existing guard and Knowledge."""
import json
import os
import sys

import knowledge_hook
import net_guard


def answer(payload):
    if payload.get("hook_event_name") == "pre_tool":
        blocked, reason = net_guard.decide(net_guard.hook_command(payload))
        if blocked:
            log = os.environ.get(net_guard.LOG_ENV)
            if log:
                with open(log, "a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"command": net_guard.hook_command(payload)[:400]}) + "\n")
            return {"decision": "deny", "reason": reason}
    elif payload.get("hook_event_name") == "post_tool":
        path = os.environ.get("TE_VIBE_KNOWLEDGE_SOCKET")
        if path:
            # KnowledgeChannel uses the shared Host.tool_call shape; Vibe spells
            # the result tool_output on the wire.
            payload = dict(payload, tool_response=payload.get("tool_output"))
            if payload.get("tool_error"):
                payload["error"] = payload["tool_error"]
            return json.loads(knowledge_hook._request(payload, path))
    return {}


if __name__ == "__main__":
    try:
        result = answer(json.load(sys.stdin))
    except (OSError, ValueError, TypeError, AttributeError):
        # A guard that cannot decide must stop the run, not silently permit it.
        result = {"decision": "deny", "reason": "Benchmark hook could not read this call"}
    print(json.dumps(result))
