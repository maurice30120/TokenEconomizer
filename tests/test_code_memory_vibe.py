"""Vibe sessions as Code Memory's source: the observed read of a unified session, the proposal
it grounds, and the mention that delivers the Relevant Code Memory after a tool call.

The learning path folds what the session itself recorded: a read is evidence when the tool's
own structured result says it covered the whole file -- never because text a hook added to a
result names a file. Delivery goes through the hook dispatcher every host replays; Vibe
carries the Relevant Code Memory in `hook_specific_output.additional_context`, which Vibe 3.2
inserts into the request that follows the tool call.
"""
import hashlib
import json
from pathlib import Path

import pytest

from fixtures import unified_session
from tokeneconomizer.code_memory.digest import session_unit
from tokeneconomizer.code_memory.observation import records, reads
from tests.test_live_hooks import env, repo, store_for  # noqa: F401

OBSERVED = "def alpha(): return 1\n"
CLAIM = "Source holds alpha"
INJECTION = "source.py holds alpha"
FULL_BLOCK = ("You're exploring this part of the code. "
              "Use the following knowledge from previous sessions to guide your exploration.\n"
              '- "source.py holds alpha"\n')
# The line Vibe already showed for a delivery, and the notice the person reads once the card
# itself is shown under it: the block above, whole and in its own order (#236).
NOTICE = "TokenEconomizer: injected Relevant Code Memory for source.py after file_system.bash"
FULL_NOTICE = NOTICE + "\n\n" + FULL_BLOCK


def message(role, content, **fields):
    """A message entry as the unified checkpoint chunk stores it."""
    return {"message": dict(role=role, content=content, **fields)}


def tool_effect(call_id, name, args, structured, status="completed"):
    """A settled tool effect: the session's own record of one tool call -- the qualified
    name, the input, and the tool's own structured result."""
    return {
        "type": "effect", "toolCallId": call_id,
        "detail": {"kind": "tool", "toolName": name, "input": args},
        "state": {"status": status,
                  "output": {"type": "success" if status == "completed" else "failure",
                             "content": [], "structured_content": structured}},
    }


def read_result(path, content, offset=0, next_offset=None, was_truncated=False,
                lines=None, total=None, size=None):
    """The structured result Vibe's read tool returns for a file read."""
    total = len(content.splitlines()) if total is None else total
    lines = total if lines is None else lines
    size = len(content.encode()) if size is None else size
    return {"content": content, "path": path, "offset": offset, "next_offset": next_offset,
            "was_truncated": was_truncated, "lines_read": lines, "total_lines": total,
            "file_size_bytes": size, "returned_bytes": size}


def read_session(root, hook_text=None, name="source.py", observed=OBSERVED, **read_kwargs):
    """A one-prompt session that read `name` completely. The tool result carries the rendered
    text the model saw plus `hook_text` -- the way Vibe appends hook-added text to a tool
    result -- while the effect carries the tool's own structured result.

    `observed` is the text the read returned: a caller whose attempt writes its own declaration
    passes it, so the digest shows that attempt's code and not this module's fixture.
    """
    absolute = str(Path(root) / name)
    parts = [{"type": "text", "text": "content: " + observed}]
    if hook_text:
        parts.append({"type": "text", "text": hook_text})
    entries = [
        message("user", [{"type": "text", "text": "please read " + name}]),
        message("assistant", [{"type": "tool_call", "id": "call_1", "name": "read_file",
                               "arguments": {"raw": json.dumps({"path": name}),
                                             "type": "json", "value": {"path": name}}}]),
        message("tool", parts, tool_call_id="call_1", outcome="success"),
    ]
    effects = [tool_effect("call_1", "file_system.read_file", {"path": name},
                           read_result(absolute, observed, **read_kwargs))]
    return entries, effects


def vibe_reads(tmp_path, entries, effects):
    session = unified_session(tmp_path / "session", entries, effects)
    return reads(records(session, host="vibe"), tmp_path, host="vibe")


# ---- the observed read is the evidence -------------------------------------------------------

def test_a_complete_read_is_evidence_anchored_in_the_observed_bytes(tmp_path):
    (tmp_path / "source.py").write_text(OBSERVED)
    entries, effects = read_session(tmp_path)
    _position, read, = vibe_reads(tmp_path, entries, effects)[0]
    assert read["path"] == "source.py"
    assert read["record"]["proof"] == {
        "path": "source.py", "sha256": hashlib.sha256(OBSERVED.encode()).hexdigest()}


@pytest.mark.parametrize("kwargs", [
    {"next_offset": 1}, {"was_truncated": True}, {"lines": 1, "total": 2}, {"size": 99},
])
def test_a_read_that_did_not_cover_the_whole_file_proves_nothing(tmp_path, kwargs):
    (tmp_path / "source.py").write_text(OBSERVED)
    entries, effects = read_session(tmp_path, **kwargs)
    assert vibe_reads(tmp_path, entries, effects) == []


def test_a_failed_call_names_no_read(tmp_path):
    (tmp_path / "source.py").write_text(OBSERVED)
    entries, _ = read_session(tmp_path)
    session = unified_session(tmp_path / "session", entries, effects=[
        tool_effect("call_1", "file_system.read_file", {"path": "source.py"},
                    {"error": "gone"}, status="failed")])
    events = records(session, host="vibe")
    assert reads(events, tmp_path, host="vibe") == []
    assert reads([dict(e, message=dict(e["message"], outcome="error")) for e in events],
                 tmp_path, host="vibe") == []


def test_hook_added_text_is_no_prompt_so_no_work_sequence(tmp_path):
    """A user entry that only carries what a hook added (Vibe marks it vibe.hookContext)
    starts no work sequence: a session that holds nothing else has no unit at all."""
    (tmp_path / "source.py").write_text(OBSERVED)
    entries, effects = read_session(tmp_path)
    entries[0] = {"message": {"role": "user", "content": [
        {"type": "text", "text": "TokenEconomizer: added a map naming source.py",
         "_meta": {"vibe.hookContext": {"point": "session_start"}}}]}}
    session = unified_session(tmp_path / "session", entries, effects)
    assert session_unit(session, tmp_path, "s0", host="vibe") is None


# ---- learning: propose from the observed read, refuse what it does not ground ---------------

def learn(tmp_path, env, repo, monkeypatch, hook_text=None, candidates=(), sid="s1"):
    """Two finished Vibe sessions (the second `sid`) folded through the live hooks, each one
    prompt and one complete read of source.py, with the proposer answering `candidates`; the
    proposer's cadence (3 sessions) is met on the second fold, and its ref names that
    session's read. Returns the env and the prompts the proposer was given."""
    from tests.test_live_hooks import call
    (Path(repo) / "source.py").write_text(OBSERVED)
    (Path(repo) / "other.py").write_text("def other(): return 2\n")
    from tokeneconomizer.plugin import sidecall
    prompts = []

    def runner(prompt, model):
        prompts.append(prompt)
        return json.dumps({"extractors": [], "facts": list(candidates)}), 5

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    for name in ("s0", sid):
        entries, effects = read_session(repo, hook_text=hook_text)
        session_dir = unified_session(tmp_path / f"vibe-{name}", entries, effects, sid=name)
        base = {"session_id": name, "cwd": str(repo), "transcript_path": str(session_dir)}
        call(enabled, dict(base, hook_event_name="SessionStart", source="startup"), "vibe")
        call(enabled, dict(base, hook_event_name="SessionEnd", reason="other"), "vibe")
    return enabled, prompts


def stage_of(env, repo):
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Vibe
    ctx = LiveContext.build(Vibe(), str(repo), env)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    stage.workspace = str(repo)
    return stage


def test_observed_read_is_admitted_and_anchored(tmp_path, env, repo, monkeypatch):
    enabled, prompts = learn(tmp_path, env, repo, monkeypatch, candidates=[
        {"id": "k", "claim": CLAIM, "injection": INJECTION,
         "sources": [{"ref": "s1/0.0", "symbol": "alpha"}],
         "detector": {"kind": "proof"}}])
    assert len(prompts) == 1 and "s1/0.0" in prompts[0]
    fact, = stage_of(enabled, repo).facts.values()
    assert (fact.claim, fact.state) == (CLAIM, "ACTIVE")
    assert [proof["path"] for proof in fact.spec["proof"]] == ["source.py"]
    assert fact.spec["provenance"] == {"sources": [{"path": "source.py", "session": "s1",
                                                   "symbol": "alpha"}]}


def test_a_source_the_session_never_read_is_out_of_the_digest(tmp_path, env, repo, monkeypatch):
    """The hook-added text names other.py; only the observed read is evidence, so the
    candidate grounded on other.py is refused and the one on the read is admitted."""
    enabled, _ = learn(
        tmp_path, env, repo, monkeypatch,
        hook_text="Relevant: other.py holds the rest of the story",
        candidates=[
            {"id": "k", "claim": CLAIM, "injection": INJECTION,
             "sources": [{"ref": "s1/0.0", "symbol": "alpha"}],
             "detector": {"kind": "proof"}},
            {"id": "hooked", "claim": "Other is the rest", "injection": "other is the rest",
             "sources": [{"ref": "s0/0.1"}], "detector": {"kind": "proof"}},
        ])
    stage = stage_of(enabled, repo)
    assert [fact.claim for fact in stage.facts.values()] == [CLAIM]
    (fact,) = stage.facts.values()
    assert fact.spec["provenance"] == {"sources": [{"path": "source.py", "session": "s1",
                                                   "symbol": "alpha"}]}


# ---- delivery: a mention names the signal, the following request gets the full card --------

def mention_call(enabled, repo, sid, command="cat source.py"):
    from tests.test_live_hooks import call
    return call(enabled, {
        "hook_event_name": "post_tool", "session_id": sid, "cwd": str(repo),
        "tool_name": "file_system.bash", "tool_call_id": "call_9",
        "tool_input": {"timeout": 120, "command": command}, "tool_status": "success",
        "tool_output": {"command": command, "returncode": 0, "stderr": "",
                        "stdout": OBSERVED, "timed_out": False, "was_truncated": False},
    }, "vibe")


def learned(tmp_path, env, repo, monkeypatch):
    """A repository whose Code Memory holds one ACTIVE card covering `source.py`."""
    enabled, _ = learn(tmp_path, env, repo, monkeypatch, candidates=[
        {"id": "k", "claim": CLAIM, "injection": INJECTION,
         "sources": [{"ref": "s1/0.0", "symbol": "alpha"}],
         "detector": {"kind": "proof"}}])
    return enabled


def test_a_mention_in_a_later_session_delivers_the_full_relevant_code_memory(
        tmp_path, env, repo, monkeypatch):
    enabled = learned(tmp_path, env, repo, monkeypatch)
    delivered = {
        "hook_specific_output": {"additional_context": FULL_BLOCK},
        "system_message": FULL_NOTICE,
    }
    assert mention_call(enabled, repo, "deliver") == delivered
    assert mention_call(enabled, repo, "deliver") == {}
    assert mention_call(enabled, repo, "other-session") == delivered


def test_the_notice_shows_the_card_and_the_agent_still_gets_that_block_once(
        tmp_path, env, repo, monkeypatch):
    """#236: what the person reads IS what the model was given.

    The card the agent receives is pinned here against the block the plugin produced before the
    notice showed it -- a literal in this module, never recomputed from the answer -- so a change
    to the display cannot move the model's context, and the display is a second key rather than a
    second send: the block reaches the agent once, in `additional_context`, and appears in
    `system_message` only for the person.
    """
    enabled = learned(tmp_path, env, repo, monkeypatch)
    delivered = mention_call(enabled, repo, "unchanged")
    assert delivered["hook_specific_output"] == {"additional_context": FULL_BLOCK}
    assert set(delivered) == {"hook_specific_output", "system_message"}
    assert delivered["system_message"].startswith(NOTICE + "\n")
    assert FULL_BLOCK in delivered["system_message"]


@pytest.mark.parametrize("blocked,overrides,command", [
    ("off", {"TE_CODE_MEMORY": "off"}, "cat source.py"),
    ("shadow", {"TE_SHADOW": "1"}, "cat source.py"),
    ("exhausted", {"TE_CODE_MEMORY_MAX_TOKENS": "1"}, "cat source.py"),
    ("no-signal", {}, "cat other.txt"),
])
def test_nothing_is_shown_when_no_card_is_delivered(tmp_path, env, repo, monkeypatch,
                                                    blocked, overrides, command):
    """A notice with no delivery would claim a card the model never got: the mechanism off, a
    shadow run, an exhausted allowance and a call that names no covered file all answer `{}`."""
    enabled = learned(tmp_path, env, repo, monkeypatch)
    assert mention_call(dict(enabled, **overrides), repo, f"blocked-{blocked}", command) == {}


def test_a_notice_from_another_mechanism_on_the_same_hook_still_composes(
        tmp_path, env, repo, monkeypatch):
    """The card's notice is one `system_message` among the hook's: another mechanism notifying
    on the same PostToolUse -- the loop guard's last rung here -- appends to it through the
    native `merge_outputs`, and the block stays whole, in its own order, ahead of that line."""
    from tokeneconomizer.plugin import hosts
    enabled = learned(tmp_path, env, repo, monkeypatch)
    delivered = mention_call(enabled, repo, "compose")
    guard = ("TokenEconomizer: this turn still looks stuck after a redirect (repeat, 5 tool "
             "calls). Interrupt the agent to stop it.")
    merged = hosts.merge_outputs(delivered, hosts.HOSTS["vibe"]().notice(guard))
    assert merged["hook_specific_output"] == {"additional_context": FULL_BLOCK}
    assert FULL_NOTICE in merged["system_message"]
    assert merged["system_message"].endswith("\n" + guard)


# ---- the store a container lane can attest is one session (#172) ------------------------------

def test_a_store_holding_the_one_session_is_read_as_that_session(tmp_path):
    """A task container mints the session id and writes it only at the end, so the attempt
    attests the STORE the CLI writes into (#73). The reader takes the single session inside it,
    in the one place every caller shares: handed the store, it used to look for `CURRENT` at the
    store itself, find none, and fail closed -- the digest stayed empty over ten sessions while
    the proposer was handed a blank manual (#172).
    """
    (tmp_path / "source.py").write_text(OBSERVED)
    entries, effects = read_session(tmp_path)
    store = tmp_path / "unified"
    session = unified_session(store / "only", entries, effects)
    assert records(store, host="vibe") == records(session, host="vibe")
    assert len(records(store, host="vibe")) == 3


@pytest.mark.parametrize("sessions", [0, 2])
def test_a_store_holding_no_session_or_two_proves_nothing(tmp_path, sessions):
    """Zero or two sessions make "this attempt's recording" a guess, and a guess is what ticket
    #73 forbids: the store is refused rather than picked, and the fold that cannot read it
    learns nothing instead of learning askew.
    """
    (tmp_path / "source.py").write_text(OBSERVED)
    entries, effects = read_session(tmp_path)
    store = tmp_path / "unified"
    store.mkdir()
    for index in range(sessions):
        unified_session(store / f"session-{index}", entries, effects, sid=f"session-{index}")
    assert records(store, host="vibe") == []
