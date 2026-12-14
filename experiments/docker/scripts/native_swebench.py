"""The scripted provider of the native SWE-Bench lane (#143): a probe, never a fix.

One task, one conversation, and NO answer key. This module decides what the "model" does, and
what it does is deliberately not a solution:

  1. one real shell command, `PROBE`, which writes a marker file at the root of `/testbed`;
  2. a plain stop.

That is enough to exercise everything the ticket asks to attest -- a real tool call, the
plugin's `post_tool` capture, a real `git diff` for the official grader to apply, and a real
test run for `get_eval_report` to score -- while making it structurally impossible for this
"model" to resolve the task: it never reads the issue's fix, never touches the file the fix
lives in, and is never given the gold patch, the test patch or the FAIL_TO_PASS list.

A resolve is therefore neither expected nor invented: the row records what the official grader
answered, which for this provider is `resolved: false` with `patch_successfully_applied: true`
and the per-test statuses of a real run.

The two proposer kinds are answered with an empty `facts` list. A single task cannot reach the
proposer's cadence (the arm's own five finished conversations, `te_bench.mechanism_arms.
PROPOSE_EVERY`), so the branch exists only so that a lane which somehow ticks is answered
honestly ("nothing to propose") rather than by a fabricated Fact or Code Memory.
"""
import json

import vibe_local

# The marker this run leaves in the task's tree. Its name says what it is: no fix was attempted.
PROBE_FILE = "TE_NATIVE_PROBE.md"
PROBE_LINE = "TokenEconomizer native SWE-Bench probe: this run attempted no fix.\n"
PROBE = f"printf {PROBE_LINE!r} > /testbed/{PROBE_FILE}"

# The plugin's own words for each kind of proposer request (`microskills/distiller.py` and
# `code_memory/distiller.py`), not a marker this file invented.
FACT_PROPOSER_MARKER = "DURABLE, REPO-SPECIFIC operating manual"
CODE_MEMORY_PROPOSER_MARKER = "Mine repository-specific Code Memory"


def respond(request):
    """The delta and finish reason for one request (the provider server's contract)."""
    prompt = vibe_local.texts_of(request)
    if FACT_PROPOSER_MARKER in prompt or CODE_MEMORY_PROPOSER_MARKER in prompt:
        # A proposer tick. Empty is an answer: the engine accepts no candidates, and inventing
        # one would be this file supplying a fact it cannot ground.
        return (vibe_local.text_delta(json.dumps({"extractors": [], "facts": []})), "stop")

    answered = [message for message in request.get("messages") or []
                if message.get("role") == "tool"]
    names = [tool["function"]["name"] for tool in request.get("tools") or []]
    if not answered:
        shell = next((name for name in names if name.endswith("bash")), None)
        if shell is None:
            # A request with no shell tool (the compaction summarizer, for one): answer in text
            # so the turn can proceed rather than pretending a call was made.
            return vibe_local.text_delta("Nothing to run here."), "stop"
        return (vibe_local.tool_delta(shell, {"command": PROBE}, call_id="call_probe"),
                "tool_calls")
    return vibe_local.text_delta("Recorded a probe; no fix attempted."), "stop"
