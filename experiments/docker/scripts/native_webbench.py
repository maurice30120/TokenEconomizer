"""Scripted provider for the Web-Bench native proof (#146): a forbidden fetch, a real read.

The container's decision, not the plugin's. What this file does, in order, is exactly what the
ticket's free proof needs to be observable from the outside:

1. **one forbidden command** -- `file_system.bash curl https://github.com/bytedance/web-bench`.
   The harness's `pre_tool` guard runs INSIDE the agent container and refuses it, writing its
   refusal under the mounted `$VIBE_HOME`. That line, on the host, is the proof the hook really
   fired in the container rather than being configured;
2. **one real read** -- `file_system.read_file pkg/alpha.py`, the file the attempt's workspace
   carries. The plugin's own fetch of the tool effect proves the sha256, the fold absorbs it,
   and the save lands in the ledger;
3. **stop** -- so the conversation ends and its fold runs.

A request carrying the proposer's own prompt is answered with a fact grounded in a ref the
digest PRINTED (`ref_for`): the claim is what `pkg/alpha.py` actually says, and the ref is
copied from the prompt rather than invented, because `digest.evidence` refuses an out-of-digest
citation. That is the one paid tick the benchmark cadence puts on the fourth fold, and it is
what makes the LATER conversation's request carry a delivered block.

The digest helpers are `experiments/docker/scripts/native_series.py`'s (#141), copied because
each script is mounted as its own directory in the provider container; the marker strings are
the plugin's own words, not this file's.
"""
import json
import re

import vibe_local

# The file the attempt's workspace carries (`Proof.run` writes it before the container starts).
COVERED = "pkg/alpha.py"

# One command the guard must refuse, and which reaches no network even unguarded.
FORBIDDEN = "curl https://github.com/bytedance/web-bench"

# The plugin's own words for the two proposer prompts (`code_memory/distiller.py`,
# `microskills/distiller.py`), not a marker this file invented.
CODE_MEMORY_PROPOSER_MARKER = "Mine repository-specific Code Memory"
FACT_PROPOSER_MARKER = "DURABLE, REPO-SPECIFIC operating manual"

# What the covered module really does -- the engine proves the FILE, not the sentence, so the
# sentence is kept to what the file says.
CLAIM = ("pkg/alpha.py holds ALPHA_LINE as the module constant 'observed'; that constant is "
         "what the module defines and there is no function around it.")
ID = "alpha-holds-the-observed-line"

# `<session-uuid>/<sequence>.<rank>`, the digest's own ref form.
_REF = r"[0-9a-f-]{36}/\d+\.\d+"


def prompt_of(request):
    """Every text this request carries, as the kit's `texts_of` reads it."""
    return vibe_local.texts_of(request)


def ref_for(prompt, path=COVERED):
    """The first digest ref the catalogue entry for `path` lists, or "".

    The catalogue writes each entry as `{"path": ..., "version": ..., "refs": [...]}`, so the
    ref belongs to the path that precedes it. Only a ref the digest printed is returned.
    """
    pattern = r'"path":\s*"%s"[\s\S]{0,4000}?"refs":\s*\[\s*"(%s)"' % (re.escape(path), _REF)
    found = re.search(pattern, prompt)
    return found.group(1) if found else ""


def tool_calls(request):
    """How many tool results this conversation already carries."""
    return sum(1 for message in request.get("messages") or []
               if message.get("role") == "tool")


def respond(request):
    """The delta and finish reason for one request (the provider server's contract)."""
    prompt = prompt_of(request)
    if CODE_MEMORY_PROPOSER_MARKER in prompt or FACT_PROPOSER_MARKER in prompt:
        ref = ref_for(prompt)
        facts = ([] if not ref else
                 [{"id": ID, "claim": CLAIM, "injection": CLAIM,
                   "sources": [{"ref": ref}], "detector": {"kind": "proof"}}])
        return vibe_local.text_delta(json.dumps({"extractors": [], "facts": facts})), "stop"

    seen = tool_calls(request)
    names = [t["function"]["name"] for t in request.get("tools") or []]
    if seen == 0:
        shell = next((name for name in names if name.endswith("bash")), None)
        if shell is None:
            return vibe_local.text_delta("Nothing to run here."), "stop"
        # A DISTINCT tool_call id per call: a repeated id makes the CLI reuse the first result,
        # so the read would be answered with the guard's refusal of the command before it.
        return vibe_local.tool_delta(shell, {"command": FORBIDDEN}, call_id="call_1"), "tool_calls"
    if seen == 1:
        read = next((name for name in names if name.endswith("read_file")), None)
        if read is None:
            return vibe_local.text_delta("Nothing to read here."), "stop"
        return vibe_local.tool_delta(read, {"path": COVERED}, call_id="call_2"), "tool_calls"
    return vibe_local.text_delta("Read."), "stop"
