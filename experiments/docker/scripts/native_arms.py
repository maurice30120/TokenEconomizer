"""The one free Vibe scenario the four arms run (#142): read the covered module, run the check.

The four arms of `te_bench.mechanism_arms.FOUR_ARMS` are compared on the SAME scenario, so
there is one scripted provider for all of them and this is it. What differs between arms is
only the native configuration the Series writes (`arms.native_config`), never the scenario,
never the prompt and never a cadence.

Each task is one native conversation of three turns:

  1. the CLI's own `file_system.read_file` of `COVERED` -- the read the plugin's `post_tool`
     hook captures, and the observation a Code Memory claim is later proved against;
  2. one real shell command, `CHECK` -- the repository's check, printing what a passing run
     prints. This is what gives the native micro-skills digest its command evidence
     (`_cmd_blob`, `_ran_tests`), so a Fact with a `ran_tests` detector is *exercised* rather
     than merely proposed;
  3. a plain stop.

The decisions live here; the chunks, the usage and the request log are `provider_server.py`'s
and the driver kit's (`tests/drivers/vibe_local.py`), imported read-only exactly as the host
pilot imports it. Nothing here writes plugin state, admits an entry, or names a digest ref it
was not handed: an invented ref is refused as `out-of-digest`, so this file can only answer
the prompt it was asked.

Which request is which:

* a request carrying the native Fact context (`DURABLE, REPO-SPECIFIC operating manual`) is
  the micro-skills proposer tick: answer with a Fact, cited on the two most recent digests the
  prompt printed;
* a request carrying the Code Memory context (`Mine repository-specific Code Memory`) is
  Code Memory's tick: answer with a Code Memory candidate grounded on the digest's own ref;
* the COMBINED arm's tick is ONE call carrying BOTH contexts (`code_memory.fold.SharedProposer`),
  so it is answered with one `facts` list holding both kinds -- the Fact without `sources`, the
  Code Memory with them, which is exactly how the shared proposer classifies them;
* any other request is a session turn (read, check, stop).
"""
import json
import re

import vibe_local

# The one file this scenario reads, relative to the checkout the CLI runs in.
COVERED = "pkg/alpha.py"

# The repository's check. A real command with a real exit status, printing the line a passing
# run prints -- which is what the Fact's detector confirms on and what the claim states.
CHECK = "printf 'pytest: 1 passed in 0.01s'"

# The plugin's own words for each kind of request (`microskills/distiller.py`,
# `code_memory/distiller.py`), not a marker this file invented.
FACT_PROPOSER_MARKER = "DURABLE, REPO-SPECIFIC operating manual"
CODE_MEMORY_PROPOSER_MARKER = "Mine repository-specific Code Memory"

# ---- the native Fact (no `sources`: the shared proposer's own classification) --------------
# A durable interface fact about this repository, in the shape the protocol mines: the
# canonical check invocation. `detector.scope` is a built-in predicate name the distiller
# resolves (`PREDICATES["ran_tests"]`), and `confirm` is matched against the command output.
FACT_ID = "pytest-is-the-repository-check"
FACT_CLAIM = ("This repository's check runs through pytest and reports its result as "
              "`<n> passed`.")
FACT_INJECTION = ("This repository's check runs through pytest; a passing run prints the line "
                  "`1 passed`.")
FACT_DETECTOR = {"scope": "ran_tests", "confirm": "passed"}

# ---- the Code Memory candidate (with `sources`) ---------------------------------------------
# What the covered module really does, stated no more strongly than the file supports: the
# engine proves the *file* through the `sha256` of the read, not the sentence.
CODE_MEMORY_ID = "alpha-describe-returns-the-line"
CODE_MEMORY_CLAIM = ("pkg/alpha.py holds ALPHA_LINE as the module constant 'observed' and defines "
                   "describe(), which returns ALPHA_LINE unchanged; a caller of describe() "
                   "therefore reads the constant it was defined with, not a copy.")

# `<session-uuid>/<sequence>.<rank>`, the digest's own ref form.
_REF = r"[0-9a-f-]{36}/\d+\.\d+"
_CITE = r'"iid":\s*"([^"]+)"'


def prompt_of(request):
    """Every text this request carries, as the kit's `texts_of` reads it."""
    return vibe_local.texts_of(request)


def cites(prompt):
    """The digest task ids the proposer prompt printed, oldest first.

    The native context lists its window as `{"iid": ...}` entries; a Fact is grounded by
    citing at least `distiller.MIN_CITE` of them, and only ones the prompt really printed --
    the same rule that makes an invented digest ref useless to Code Memory.
    """
    return re.findall(_CITE, prompt)


def ref_for(prompt, path=COVERED):
    """The first digest ref the catalogue entry for `path` lists, or "".

    The catalogue (`code_memory/digest._entry`) writes each entry as
    `{"path": ..., "version": ..., "refs": [...]}`, so the ref belongs to the path that
    precedes it. Only a ref the digest printed is returned: `digest.evidence` refuses
    anything else as `out-of-digest`.
    """
    pattern = r'"path":\s*"%s"[\s\S]{0,4000}?"refs":\s*\[\s*"(%s)"' % (re.escape(path), _REF)
    found = re.search(pattern, prompt)
    return found.group(1) if found else ""


def proposals(prompt):
    """The `facts` one proposer tick is answered with: each kind only where it was asked for."""
    facts = []
    if FACT_PROPOSER_MARKER in prompt:
        cited = cites(prompt)
        # No cite, no candidate: a Fact needs MIN_CITE confirming digests and this file will
        # not invent one. The engine accepts an empty list.
        if len(cited) >= 2:
            facts.append({"id": FACT_ID, "claim": FACT_CLAIM, "injection": FACT_INJECTION,
                          "high_stakes": False, "detector": dict(FACT_DETECTOR),
                          "cite": cited[-2:]})
    if CODE_MEMORY_PROPOSER_MARKER in prompt:
        ref = ref_for(prompt)
        if ref:
            facts.append({"id": CODE_MEMORY_ID, "claim": CODE_MEMORY_CLAIM,
                          "injection": CODE_MEMORY_CLAIM, "sources": [{"ref": ref}],
                          "detector": {"kind": "proof"}})
    return facts


def respond(request):
    """The delta and finish reason for one request (the provider server's contract)."""
    prompt = prompt_of(request)
    if FACT_PROPOSER_MARKER in prompt or CODE_MEMORY_PROPOSER_MARKER in prompt:
        return (vibe_local.text_delta(json.dumps({"extractors": [], "facts": proposals(prompt)})),
                "stop")

    answered = [m for m in request.get("messages") or [] if m.get("role") == "tool"]
    names = [t["function"]["name"] for t in request.get("tools") or []]
    if not answered:
        read = next((name for name in names if name.endswith("read_file")), None)
        if read is None:
            # A request without the repository's tools -- the compaction summarizer, for one --
            # has no call to make; answer in text so the turn can proceed.
            return vibe_local.text_delta("Nothing to read here."), "stop"
        return vibe_local.tool_delta(read, {"path": COVERED}, call_id="call_read"), "tool_calls"
    if len(answered) == 1:
        shell = next((name for name in names if name.endswith("bash")), None)
        if shell is None:
            return vibe_local.text_delta("Read."), "stop"
        return (vibe_local.tool_delta(shell, {"command": CHECK}, call_id="call_check"),
                "tool_calls")
    return vibe_local.text_delta("Read, and the check passes."), "stop"
