"""The scripted provider of the historical Vibe SWE-Bench lane (#159): a probe, never a fix.

This is `native_swebench.py`'s decision module for the OTHER SWE-Bench lane -- #154's
historical one, where the real CLI runs inside the instance's own official image. The
decisions are the same class of decisions, for the same reason: a task must be able to
produce a conversation, a real tool call, a real diff and a real native trace without this
file knowing or supplying anything only an answer key knows.

  1. one real shell command, `PROBE`, which writes a marker at the root of `/testbed`;
  2. one real read of `READ`, a file the task's own checkout holds;
  3. a plain stop.

`READ` is not decoration. It is the observation the benchmark's `post_tool` relay captures,
so the lane can show that a real read reached the harness rather than only that a model was
answered.

A resolve is neither expected nor invented: this module never reads the issue's fix, never
touches the file the fix lives in, and is never given the gold patch, the test patch or the
`FAIL_TO_PASS` list. What the row records for grading is the grader's own answer -- and on a
host with no official grader that answer is `grading_unavailable`, not `resolved: false`.

The two proposer kinds are answered with EMPTY lists. A scripted module that proposed a Fact
or a Code Memory card would be this file supplying evidence it cannot ground; the honest answer
is that the proposer was called and had nothing to propose, and the row then says the cycle
happened and delivered nothing.
"""
import json

import vibe_local

# The marker this run leaves in the task's tree. Its name says what it is: no fix was attempted.
PROBE_FILE = "TE_VIBE_PROBE.md"
PROBE_LINE = "TokenEconomizer historical Vibe SWE-Bench probe: this run attempted no fix.\n"
PROBE = f"printf {PROBE_LINE!r} > /testbed/{PROBE_FILE}"

# A file every SWE-Bench instance of this window holds, and that no fix of theirs lives in.
# A miss costs the observation, not the task: the provider answers the next request anyway.
READ = "setup.cfg"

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
    if len(answered) == 1:
        read = next((name for name in names if name.endswith("read_file")), None)
        if read is not None:
            return (vibe_local.tool_delta(read, {"path": READ}, call_id="call_read"),
                    "tool_calls")
    return vibe_local.text_delta("Recorded a probe and read a file; no fix attempted."), "stop"
