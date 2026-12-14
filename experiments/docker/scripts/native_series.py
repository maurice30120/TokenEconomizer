"""Scripted provider for the Series A/B (#141): one real read, one grounded proposal, then done.

The container's decision, not the plugin's: which tool a turn calls, and what the proposer's
model answers. Everything the ticket asks to be *native* happens on the plugin's side of
this file -- the read is the CLI's own `file_system.read_file`, the capture is the
`post_tool` hook, the proposal is resolved against the digest the fold absorbed, and its
proof is the `sha256` the plugin computes from the file it read.

The covered code is `pkg/alpha.py` of the Series' checkout (`COVERED`), a real module with a
real mechanism; the claim below is what that module actually does. Nothing here writes state,
proposes an entry directly, or names a digest ref it did not receive: when the digest the
proposer was handed carries no ref for `COVERED`, the answer is an empty `facts` list, which
the engine accepts (design: "an empty facts list ... is accepted"). A model that invents a
ref would be refused as `out-of-digest`, so this file cannot manufacture the Code Memory either
way; it can only answer the prompt it was asked.

Which request is which:

* a request carrying the Code Memory context (`Mine repository-specific Code Memory`, inside the
  shared proposer's prompt, which `sidecall.vibe_call` runs as `vibe -p`) is the paid tick:
  answer it with `{extractors, facts}`;
* any other request is a session turn: read `COVERED` once, then stop.
"""
import json
import re

import vibe_local

# The one file this Series' code reads, relative to the checkout the CLI runs in.
COVERED = "pkg/alpha.py"

# The plugin's own words for each kind of request (`code_memory/distiller.py`,
# `microskills/distiller.py`), not a marker this file invented.
CODE_MEMORY_PROPOSER_MARKER = "Mine repository-specific Code Memory"
FACT_PROPOSER_MARKER = "DURABLE, REPO-SPECIFIC operating manual"

# What the covered module really does: `describe()` returns the module constant `ALPHA_LINE`,
# which `pkg/beta.py` reports through, so a caller of either reads the same string. The
# engine proves the *file*, not the sentence -- which is why the sentence is kept to what the
# file says.
CLAIM = ("pkg/alpha.py holds ALPHA_LINE as the module constant 'observed' and defines "
         "describe(), which returns ALPHA_LINE unchanged; a caller of describe() therefore "
         "reads the constant it was defined with, not a copy.")
ID = "alpha-describe-returns-the-line"

# `<session-uuid>/<sequence>.<rank>`, the digest's own ref form.
_REF = r"[0-9a-f-]{36}/\d+\.\d+"


def prompt_of(request):
    """Every text this request carries, as the kit's `texts_of` reads it."""
    return vibe_local.texts_of(request)


def ref_for(prompt, path=COVERED):
    """The first digest ref the catalogue entry for `path` lists, or "".

    The catalogue (`code_memory/digest._entry`) writes each entry as
    `{"path": ..., "version": ..., "refs": [...], ...}`, so the ref belongs to the path that
    precedes it. Only a ref the digest printed is returned: that is the whole point of citing
    one, and `digest.evidence` refuses anything else as `out-of-digest`.
    """
    pattern = r'"path":\s*"%s"[\s\S]{0,4000}?"refs":\s*\[\s*"(%s)"' % (re.escape(path), _REF)
    found = re.search(pattern, prompt)
    return found.group(1) if found else ""


def respond(request):
    """The delta and finish reason for one request (the provider server's contract)."""
    prompt = prompt_of(request)
    if CODE_MEMORY_PROPOSER_MARKER in prompt or FACT_PROPOSER_MARKER in prompt:
        ref = ref_for(prompt)
        facts = ([] if not ref else
                 [{"id": ID, "claim": CLAIM, "injection": CLAIM, "sources": [{"ref": ref}],
                   "detector": {"kind": "proof"}}])
        return vibe_local.text_delta(json.dumps({"extractors": [], "facts": facts})), "stop"

    answered = any(m.get("role") == "tool" for m in request.get("messages") or [])
    if answered:
        return vibe_local.text_delta("Read."), "stop"
    names = [t["function"]["name"] for t in request.get("tools") or []]
    read = next((name for name in names if name.endswith("read_file")), None)
    if read is None:
        # A request without the repository's tools -- the compaction summarizer, for one --
        # has no call to make; answer in text so the turn can proceed.
        return vibe_local.text_delta("Nothing to read here."), "stop"
    return vibe_local.tool_delta(read, {"path": COVERED}), "tool_calls"
