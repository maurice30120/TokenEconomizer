"""The scripted provider of the SWE-Bench-CL technical sequence (#144): read, probe, propose.

One task, one conversation, and NO answer key -- exactly #143's provider, plus the one thing a
sequence needs that a single task does not: a covered module the task really reads, so the
Series has an observation to prove a Code Memory on and later tasks have something to revalidate.

Each task's conversation is two real tool calls and a stop:

  1. the CLI's own `file_system.read_file` of `COVERED` -- the observation the plugin captures
     on `post_tool`, the unit its digest retains, and the bytes a Code Memory contract is later
     proved against;
  2. one real shell command, `PROBE`, which writes a marker file at the root of `/testbed`.
     This is what gives the official grader a real diff to apply and a real test run to score
     while making it structurally impossible for this "model" to resolve the task: it never
     reads the issue's fix, never touches the file the fix lives in, and is never given the
     gold patch, the test patch or the FAIL_TO_PASS list;
  3. a plain stop.

A resolve is therefore neither expected nor invented: every task's row records what
`get_eval_report` answered, which for this provider is `resolved: false` with
`patch_successfully_applied: true` and the per-test statuses of a real run.

The proposer tick is answered with ONE Code Memory candidate, grounded on a ref the digest
printed (the newest retained observation of `COVERED`). The claim is what that module really
does at the revision the admitting task presents -- the engine proves the FILE, not the
sentence -- and it is deliberately version-specific: when a later task presents different
bytes, the contract stops verifying and the product masks the card, which is the behaviour the
sequence exists to exercise. Nothing here writes plugin state, admits an entry, or names a ref
it was not handed: `digest.evidence` refuses an invented ref as `out-of-digest` and admission
refuses a proof that no longer verifies as `stale-proof`, so this file can only answer the
question it was asked.
"""
import json
import re

import vibe_local

# The module every task of the sequence reads, relative to the checkout the CLI runs in. Its
# bytes are what a Code Memory contract is proved on, so it is the one file the run must keep
# presentable in each task's own tree: the curriculum pins its digest per instance.
COVERED = "requests/hooks.py"

# The marker this run leaves in the task's tree. Its name says what it is: no fix was attempted.
PROBE_FILE = "TE_NATIVE_PROBE.md"
PROBE_LINE = "TokenEconomizer native SWE-Bench-CL probe: this run attempted no fix.\n"
PROBE = f"printf {PROBE_LINE!r} > /testbed/{PROBE_FILE}"

# The plugin's own words for each kind of proposer request (`code_memory/distiller.py`,
# `microskills/distiller.py`), not a marker this file invented.
CODE_MEMORY_PROPOSER_MARKER = "Mine repository-specific Code Memory"
FACT_PROPOSER_MARKER = "DURABLE, REPO-SPECIFIC operating manual"

# The two headers the digest prints its lists under (`microskills/distiller.DIGEST_HEADER` and
# `code_memory/distiller.EXCERPTS_HEADER`): the sessions, oldest first, and the catalogue of the
# observations they retained.
SESSIONS_HEADER = "Sessions, oldest first"
CATALOGUE_HEADER = "Retained observations, to be cited by ref"

# What `requests/hooks.py` really does on the version the admitting task presents: the module
# declares one hook event, builds the registry `default_hooks()` fills per event, and
# `dispatch_hook()` applies each registered callable to the data, replacing it only when a hook
# returns something other than None. The engine proves the file through the sha256 of the read,
# not this sentence.
CODE_MEMORY_ID = "hooks-dispatch-keeps-the-last-non-none-result"
CODE_MEMORY_CLAIM = (
    "requests/hooks.py declares HOOKS = ['response'], builds its registry through "
    "default_hooks() -- one empty list per declared event -- and dispatch_hook() calls each "
    "registered hook for the named event in turn, replacing hook_data only when a hook returns "
    "something other than None.")


def prompt_of(request):
    """Every text this request carries, as the kit's `texts_of` reads it."""
    return vibe_local.texts_of(request)


def _json_list(prompt, header):
    """The JSON list the prompt prints under `header`, or [] when it prints none."""
    at = prompt.find(header)
    while at != -1:
        start = prompt.find("[", at)
        if start == -1:
            return []
        try:
            found, _end = json.JSONDecoder().raw_decode(prompt, start)
        except ValueError:
            at = prompt.find(header, at + 1)
            continue
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []
    return []


def sessions(prompt):
    """The digest's session list, oldest first -- the last one is the session just folded."""
    return _json_list(prompt, SESSIONS_HEADER)


def catalogue(prompt):
    """The digest's catalogue of retained observations: one entry per path and version."""
    return _json_list(prompt, CATALOGUE_HEADER)


def refs_for(prompt, path=COVERED):
    """The refs the catalogue prints for `path`, in print order, across every version."""
    out = []
    for entry in catalogue(prompt):
        if str(entry.get("path") or "").replace("\\", "/") != path:
            continue
        out += [ref for ref in entry.get("refs") or [] if isinstance(ref, str)]
    return out


def ref_of_newest(prompt, path=COVERED):
    """The `path` ref the session just folded observed, or "" when the digest shows none.

    A contract is proved on the bytes the admitting task presents, so the citation is the read
    that task itself made: the newest session's ref, and only when the catalogue really prints
    it for `path`. An older version's ref would be refused as `stale-proof` -- the engine
    revalidates every contract against the tree the fold runs in -- and no ref at all is an
    honest "nothing to cite" rather than an invented one.
    """
    printed = set(refs_for(prompt, path))
    entries = sessions(prompt)
    if not entries or not printed:
        return ""
    newest = entries[-1]
    for ref in newest.get("refs") or []:
        if isinstance(ref, str) and ref in printed:
            return ref
    for sequence in newest.get("sequences") or []:
        for ref in (sequence.get("refs") or []) if isinstance(sequence, dict) else []:
            if isinstance(ref, str) and ref in printed:
                return ref
    return ""


def proposals(prompt):
    """The `facts` one proposer tick is answered with: nothing invented, nothing unrequested."""
    facts = []
    if FACT_PROPOSER_MARKER in prompt:
        # The Code Memory lane has no micro-skills proposer (`microskills: off`), so a Fact
        # context is not expected here; if one is asked, an empty list is the honest answer.
        return facts
    if CODE_MEMORY_PROPOSER_MARKER in prompt:
        ref = ref_of_newest(prompt)
        if ref:
            # `detector` is not a Code Memory's proof -- `sources` is -- but the shared payload
            # parser drops any candidate without one (`microskills.distiller.parse_payload`),
            # so a Code Memory's own kind of proof is what it declares here (#142's script does
            # the same). Admission then verifies the file, not the declaration.
            facts.append({"id": CODE_MEMORY_ID, "claim": CODE_MEMORY_CLAIM,
                          "injection": CODE_MEMORY_CLAIM, "detector": {"kind": "proof"},
                          "sources": [{"ref": ref}]})
    return facts


def _answered(request):
    return [message for message in request.get("messages") or []
            if message.get("role") == "tool"]


def _tools(request):
    return [tool["function"]["name"] for tool in request.get("tools") or []]


def respond(request):
    """The delta and finish reason for one request (the provider server's contract)."""
    prompt = prompt_of(request)
    if CODE_MEMORY_PROPOSER_MARKER in prompt or FACT_PROPOSER_MARKER in prompt:
        return (vibe_local.text_delta(json.dumps({"extractors": [], "facts": proposals(prompt)})),
                "stop")

    names = _tools(request)
    answered = _answered(request)
    if not answered:
        read = next((name for name in names if name.endswith("read_file")), None)
        if read is None:
            # A request without the repository's tools (the compaction summarizer, for one):
            # answer in text so the turn proceeds rather than pretending a call was made.
            return vibe_local.text_delta("Nothing to read here."), "stop"
        return vibe_local.tool_delta(read, {"path": COVERED}), "tool_calls"
    if len(answered) == 1:
        shell = next((name for name in names if name.endswith("bash")), None)
        if shell is not None:
            return vibe_local.tool_delta(shell, {"command": PROBE}, call_id="call_probe"), (
                "tool_calls")
    return vibe_local.text_delta("Read the module and recorded a probe; no fix attempted."), "stop"
