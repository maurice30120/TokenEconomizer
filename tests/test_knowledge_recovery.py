"""Code the conversation actually presented, as Knowledge's evidence, whatever the tool was.

Knowledge used to learn only from a read its host's own reader recognised by tool name, so a
declaration printed by an unrecognised tool -- a shell `sed`, another agent's viewer -- yielded
no observation at all. #185/#186 then matched that text against the tree at FOLD time, which is
too late: a window that covered a declaration when it was returned no longer locates once the
file has moved, and one that started or ended mid-declaration never proves one (#190).

So the evidence is taken at the instant the result is returned: the PostToolUse hook locates the
text in a hinted file AS IT STANDS THEN and keeps the window and the declarations it crosses,
with the proof of each over its own tokens (`capture.record`). The fold reads those captures and
never the disk: it checks that the transcript's result is the one captured (`proven_window`), that
the capture's root is one the caller attests, and assembles the declarations the stored windows of
ONE version covered between them -- a declaration read in pieces is one observation whose
`observed.reads` lists the ranges that contributed. A different version, root or session never
assembles, no line nobody saw is ever supplied, and no observation is ever a file proof.

A session recorded before this lane existed has no captures and recovers nothing, by name
(`capture-missing`): these tests therefore drive the hook first, which is what a real session does.

The lane is not a variant's collection step (#192): Knowledge is symbols only and the lane runs on
every fold, so nothing here names a representation. `reads` is the one collection step
`digest.session_unit` always takes, and the folds below take the product's own path.

Nothing here asserts the matcher's internals: the units and refs the digest presents, the named
refusals the fold record carries, the admission outcome and the delivered text are the surface.
"""
import hashlib
import itertools
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from fixtures import knowledge_digest, unified_session
from tokeneconomizer.knowledge.capture import record, session_dir
from tokeneconomizer.knowledge.digest import session_unit
from tokeneconomizer.knowledge.observation import reads, records
from tokeneconomizer.knowledge.stage import Knowledge
from tokeneconomizer.plugin.hosts import Vibe
from tokeneconomizer.plugin.store import Store
from tests.test_live_hooks import call, env, repo, run_session, store_for  # noqa: F401


# Three declarations, so a window can hold exactly one of them: `beta` is lines 9 to 12.
SOURCE = ("import os\n"
          "\n"
          "\n"
          "def alpha(value):\n"
          "    \"\"\"First.\"\"\"\n"
          "    return value + 1\n"
          "\n"
          "\n"
          "def beta(value):\n"
          "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
          "    total = value * 2\n"
          "    return total\n"
          "\n"
          "\n"
          "def gamma(value):\n"
          "    \"\"\"Third.\"\"\"\n"
          "    return value - 1\n")

BETA = ("def beta(value):\n"
        "    \"\"\"Second, and the one this lane learns.\"\"\"\n"
        "    total = value * 2\n"
        "    return total")

TOTAL_LINES = len(SOURCE.splitlines())


def message(role, content, **fields):
    return {"message": dict(role=role, content=content, **fields)}


def tool_effect(call_id, name, args, structured, status="completed"):
    """A settled tool effect: the session's own record of one call and its structured result."""
    return {"type": "effect", "toolCallId": call_id,
            "detail": {"kind": "tool", "toolName": name, "input": args},
            "state": {"status": status,
                      "output": {"type": "success" if status == "completed" else "failure",
                                 "content": [], "structured_content": structured}}}


def bash_effect(call_id, command, stdout, **fields):
    """A settled shell call: the shell's own structured result, as Vibe records one."""
    structured = {"command": command, "returncode": 0, "stderr": "", "stdout": stdout,
                  "timed_out": False, "was_truncated": False}
    structured.update(fields)
    return tool_effect(call_id, "file_system.bash", {"command": command}, structured)


def session_entries(command="sed -n '9,12p' source.py", call_id="call_1"):
    """A one-prompt session whose only call is the shell one."""
    return [message("user", [{"type": "text", "text": "what does beta do?"}]),
            message("assistant", [{"type": "tool_call", "id": call_id, "name": "bash",
                                   "arguments": {"raw": json.dumps({"command": command})}}]),
            message("tool", [{"type": "text", "text": ""}], tool_call_id=call_id,
                    outcome="success")]


_SESSIONS = itertools.count()


def post_tool(effect, sid="s1"):
    """One settled effect as the `post_tool` payload Vibe's hook receives for it: the tool's own
    structured result, the call's arguments, and the host's own success flag."""
    detail, state = effect["detail"], effect["state"]
    native = {"hook_event_name": "post_tool", "session_id": sid,
              "tool_name": detail["toolName"], "tool_call_id": effect["toolCallId"],
              "tool_input": detail["input"],
              "tool_status": "success" if state["status"] == "completed" else "failed",
              "tool_output": state["output"]["structured_content"]}
    return Vibe().prepare(native, {})


def hook_captures(tmp_path, root, effects, scope=None, sid="s1"):
    """The capture directory the hook leaves for one session's results, as the fold reads it: one
    `capture.record` per settled result, against the tree as it stands at that instant."""
    store = Store(str(tmp_path / f"captures{next(_SESSIONS)}"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=str(root)))
    for effect in effects:
        record(store, sid, ctx, post_tool(effect, sid), scope=scope, host="vibe")
    return session_dir(store, sid)


def vibe_reads(tmp_path, root, effects, entries=None, scope=None, **kwargs):
    """The observations one unified session yields, its recovery lane included; each call writes
    its own session directory, and the hook takes the captures first."""
    session = unified_session(tmp_path / f"session{next(_SESSIONS)}", entries or session_entries(),
                              effects)
    captures = hook_captures(tmp_path, root, effects, scope=scope)
    return reads(records(session, host="vibe"), root, host="vibe", captures=captures,
                 scope=scope, **kwargs)


# ---- what the conversation presented, captured as it was shown -------------------------------

def test_a_declaration_a_shell_printed_is_an_observation_of_that_declaration(tmp_path):
    """The lane's tracer: no reader recognises the tool, and the declaration its `stdout` showed
    whole is a partial observation of one whole declaration -- its own text, its own symbol
    proof, the range that was read -- and never a file proof."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    (position, read), = vibe_reads(tmp_path, root, effects)
    assert (position, read["path"]) == (2, "source.py")
    record = read["record"]
    assert record["partial"] is True and "proof" not in record
    assert record["content"] == BETA
    assert record["version"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    assert sorted(record["symbols"]) == ["beta"]
    assert record["symbols"]["beta"]["kind"] == "symbol"
    assert record["observed"] == {"reads": [{"offset": 9, "lines": 4}],
                                  "total_lines": TOTAL_LINES}
    # the declarations the tool did not print are not presented as observed
    assert "def alpha" not in record["content"] and "def gamma" not in record["content"]


def test_the_proof_is_the_one_the_file_held_when_the_result_was_shown(tmp_path):
    """The ticket's tracer: the file is edited ELSEWHERE after the read, and the declaration the
    shell printed is still observed, on the version that was read, with the proof computed then --
    because the fold checks the transcript against the capture and never re-reads a file. A tree
    that moved under a fold is exactly what made #185/#186 miss this."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    session = unified_session(tmp_path / "session", session_entries(), effects)
    captures = hook_captures(tmp_path, root, effects)
    # the agent edits another declaration, and appends lines: nothing of `beta` moved
    (root / "source.py").write_text(SOURCE.replace("value + 1", "value + 41")
                                    + "\n\ndef delta():\n    return 0\n")
    fold = session_unit(session, root, "s0", host="vibe", captures=captures)
    (unit,) = fold["units"]
    assert (unit["content"], unit["version"]) == (
        BETA, hashlib.sha256(SOURCE.encode("utf-8")).hexdigest())
    digest = Digest()
    digest.absorb(fold)
    evidence, _session, _origin, reason = digest.evidence({"ref": "s0/0.0", "symbol": "beta"}, root)
    assert reason is None and evidence["kind"] == "symbol" and evidence["symbol"] == "beta"
    # the proof is the read-time one: it no longer verifies against the tree the fold sees
    from tokeneconomizer.knowledge.proof import verify_proof
    assert not verify_proof(root, evidence)


def test_a_session_recorded_before_the_capture_recovers_nothing_and_says_so(tmp_path):
    """The 36 archived sessions were recorded without this hook, so they have no captures and
    recover nothing: the lane names what is missing instead of going to look for the text in a
    tree that has moved -- and never falls back to a file proof."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    record = {}
    session = unified_session(tmp_path / "session", session_entries(), effects)
    found = reads(records(session, host="vibe"), root, host="vibe", recovery=record)
    assert found == []
    assert record == lane_record(refused={"capture-missing": 1})


def test_a_cut_numbered_or_extended_print_is_refused_and_never_completed(tmp_path):
    """The excerpt is never completed from anywhere: a window that stops mid-declaration is a
    piece whose missing line is named, and a print a reader numbered or a printer padded locates
    nowhere at the instant it is shown -- so neither is an observation, and neither is guessed
    at. What the fold reports is what the hook recorded, by name."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    for printed, record in (
            (BETA.rsplit("\n", 1)[0],                 # the declaration minus its last line
             lane_record(fragments=1, refused={"uncovered-line": 1})),
            ("9:def beta(value):\n10:    return 1\n",  # a shell's line numbers
             lane_record(refused={"text-not-in-file": 1})),
            (BETA + "\n\n    return total\n",         # the declaration, then more
             lane_record(refused={"text-not-in-file": 1}))):
        effects = [bash_effect("call_1", "sed -n '9,12p' source.py", printed)]
        assert recovered_units(tmp_path, root, effects) == ([], record)


def test_a_print_of_another_version_of_the_declaration_is_refused(tmp_path):
    """The version is part of what a capture states: an older line, however small the change,
    locates nowhere in the file as it stands when the result is returned, so the window is no
    piece of this version and no hash of the presented text stands in for the file's."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"text-not-in-file": 1}))


def test_a_transcript_that_is_not_the_result_the_capture_fingerprinted_proves_nothing(tmp_path):
    """What ties a capture to a result is its fingerprint, not its call id: a transcript whose
    text moved after the read -- rewritten, truncated, replayed -- no longer matches the capture,
    and the observation is refused rather than read off the capture's version."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    captures = hook_captures(tmp_path, root, effects)
    tampered = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA.replace("* 2", "* 3") + "\n")]
    session = unified_session(tmp_path / "session", session_entries(), tampered)
    record = {}
    assert reads(records(session, host="vibe"), root, host="vibe", captures=captures,
                 recovery=record) == []
    assert record == lane_record(refused={"capture-fingerprint-mismatch": 1})


def test_a_capture_taken_in_a_checkout_the_caller_does_not_attest_proves_nothing(tmp_path):
    """A capture names the root it was proved in: the fold keeps it only when the caller attests
    that root, so a read of another checkout is never re-attributed to this one."""
    from tokeneconomizer.knowledge.provenance import Scope
    root, other = tmp_path / "repo", tmp_path / "worktree"
    root.mkdir()
    other.mkdir()
    (root / "source.py").write_text(SOURCE)
    theirs = SOURCE.replace("value * 2", "value * 3")
    (other / "source.py").write_text(theirs)
    printed = BETA.replace("value * 2", "value * 3") + "\n"
    effects = [bash_effect("call_1", f"cat {other / 'source.py'}", printed)]
    session = unified_session(tmp_path / "session", session_entries(), effects)
    events = records(session, host="vibe")
    attested = hook_captures(tmp_path, root, effects, scope=Scope(root, (other,)))
    (position, read), = reads(events, root, host="vibe", scope=Scope(root, (other,)),
                              captures=attested)
    assert (position, read["path"], Path(read["origin"])) == (2, "source.py", other.resolve())
    assert read["record"]["content"] == printed.strip("\n")
    record = {}
    assert reads(events, root, host="vibe", scope=Scope(root), captures=attested,
                 recovery=record) == []
    assert record == lane_record(refused={"capture-root-unattested": 1})


def test_two_declarations_spelled_identically_designate_neither(tmp_path):
    """An identical text is two identities, in one file or across two: the capture refuses it
    rather than picking the one that would make the proof convenient."""
    root = tmp_path / "repo"
    root.mkdir()
    twin = "def beta(value):\n    return value * 2"
    (root / "source.py").write_text(f"{twin}\n\n\n{twin}\n")
    effects = [bash_effect("call_1", "cat source.py", twin + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"ambiguous-declaration": 1}))
    # two files carrying it: both hinted, so which one the result showed is not knowable
    (root / "a.py").write_text(f"{twin}\n")
    (root / "b.py").write_text(f"{twin}\n")
    effects = [bash_effect("call_1", "cat a.py b.py", twin + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"ambiguous-declaration": 1}))


def test_a_declaration_whose_qualified_name_the_file_repeats_is_ambiguous(tmp_path):
    """`read` twice in one module is one name for two identities: no proof of it could be
    verified afterwards, so the capture refuses it rather than building one."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text("def read():\n    return 1\n\n\ndef read():\n    return 2\n")
    effects = [bash_effect("call_1", "sed -n '1,2p' source.py", "def read():\n    return 1")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"ambiguous-declaration": 1}))


def test_a_language_no_grammar_reads_gets_no_file_proof(tmp_path):
    """The granularity's rule: an unsupported language is diagnosed, and the fact that the whole
    file was printed changes nothing -- there is no fallback to the file."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "notes.rb").write_text("def beta(value)\n  value * 2\nend\n")
    effects = [bash_effect("call_1", "cat notes.rb", "def beta(value)\n  value * 2\nend\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"unsupported-language": 1}))


def test_a_file_that_does_not_parse_or_declares_nothing_gets_no_file_proof(tmp_path):
    """Both refusals are named and neither yields an observation: a parse failure is an
    impossibility of analysis, and a module of statements declares no symbol."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "broken.py").write_text("def beta(value):\n    return value +1 +\n")
    assert recovered_units(tmp_path, root, [bash_effect(
        "call_1", "cat broken.py", "def beta(value):\n    return value +1 +\n")]) == (
        [], lane_record(refused={"unparsed-file": 1}))
    (root / "plain.py").write_text("VALUE = 1\nOTHER = VALUE + 1\n")
    assert recovered_units(tmp_path, root, [bash_effect(
        "call_1", "cat plain.py", "VALUE = 1\nOTHER = VALUE + 1\n")]) == (
        [], lane_record(refused={"no-declaration": 1}))


def test_a_truncated_or_timed_out_result_is_never_trusted_whole(tmp_path):
    """The tool's own cut is the one thing the text cannot show: a result that says it was
    truncated or timed out is refused whether or not the declaration looks complete."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    for fields in ({"was_truncated": True}, {"timed_out": True}):
        effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n", **fields)]
        assert recovered_units(tmp_path, root, effects) == (
            [], lane_record(refused={"truncated-output": 1}))


def test_a_result_that_names_no_path_is_refused(tmp_path):
    """The text alone cannot locate a file: with no path-like token in the call or its output
    there is nothing to capture it against, and nothing searches the repository for one."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "echo", BETA + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"no-path-hint": 1}))


def test_an_output_outside_every_attested_root_proves_nothing(tmp_path):
    """A hint may name another checkout; only the roots the caller attests are evidence, and a
    path outside them is its own named refusal."""
    root, other = tmp_path / "repo", tmp_path / "other"
    root.mkdir()
    other.mkdir()
    (root / "source.py").write_text(SOURCE)
    (other / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", f"cat {other / 'source.py'}", BETA + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"unattested-path": 1}))


def test_a_call_the_host_did_not_settle_as_a_success_is_refused(tmp_path):
    """Attestation is the host's, not the text's: a failed call that happens to show a
    declaration the file still holds is no evidence that the model read it."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [tool_effect("call_1", "file_system.bash",
                           {"command": "sed -n '9,12p' source.py"},
                           {"command": "sed -n '9,12p' source.py", "returncode": 1,
                            "stderr": "", "stdout": BETA + "\n"},
                           status="failed")]
    assert recovered_units(tmp_path, root, effects) == (
        [], lane_record(refused={"unattested-output": 1}))


# ---- complementary windows: one symbol, covered by the ranges of one version -----------------
#
# A declaration read in pieces -- different results, different moments -- is the same evidence as
# one read whole, as long as every line of it was in one of the windows and all of them were taken
# on ONE version of the file. The assembly is arithmetic over the stored ranges: it never asks the
# disk for a line nobody saw.

SIGNATURE = 'def beta(value):'
DOC = '    """Second, and the one this lane learns."""'
BODY = '    total = value * 2'
RETURN = '    return total'


def recovered_units(tmp_path, root, effects, entries=None, scope=None):
    """The observations one session yields through the lane, and the record of its refusals."""
    record = {}
    return vibe_reads(tmp_path, root, effects, entries, scope=scope, recovery=record), record


def lane_record(observations=0, whole=0, assembled=0, fragments=0, refused=None):
    """The lane's own record: what it proved from one window, what it assembled from pieces, how
    many windows it weighed as pieces, and what it refused by name. A symbol one window covered
    and a symbol several windows covered are counted apart, so neither can hide behind the other.
    """
    return {"observations": observations, "whole": whole, "assembled": assembled,
            "fragments": fragments, "refused": refused or {}}


def lane_of(tmp_path, root, entries, effects, scope=None):
    """The observations one unified session yields through the lane, and the lane's record."""
    record = {}
    return vibe_reads(tmp_path, root, effects, entries, scope=scope, recovery=record), record


def shell_calls(steps, prompt="what does beta do?"):
    """A one-prompt session's messages and its settled shell effects, in call order.

    `steps` are `(command, stdout, said)` triples: the call, the result the shell returned, and
    what the assistant wrote beside the next call -- which is where a comment about the reads
    before it belongs.
    """
    entries = [message("user", [{"type": "text", "text": prompt}])]
    effects = []
    for number, (command, stdout, said) in enumerate(steps):
        call_id = f"call_{number}"
        blocks = [{"type": "text", "text": said}] if said else []
        blocks.append({"type": "tool_call", "id": call_id, "name": "bash",
                       "arguments": {"raw": json.dumps({"command": command})}})
        entries += [message("assistant", blocks),
                    message("tool", [{"type": "text", "text": ""}], tool_call_id=call_id,
                            outcome="success")]
        effects.append(bash_effect(call_id, command, stdout))
    return entries, effects


def multi_reads(tmp_path, root, steps, scope=None):
    """The observations one Vibe session of several shell calls yields, and the lane's record."""
    entries, effects = shell_calls(steps)
    return lane_of(tmp_path, root, entries, effects, scope=scope)


def assembled_unit(tmp_path, root, steps, iid="s0", scope=None):
    """The digest unit one multi-read session becomes, and the lane's record."""
    entries, effects = shell_calls(steps)
    session = unified_session(tmp_path / f"session{next(_SESSIONS)}", entries, effects)
    captures = hook_captures(tmp_path, root, effects, scope=scope)
    record = {}
    return session_unit(session, root, iid, host="vibe", captures=captures, scope=scope,
                        recovery=record), record


def test_two_complementary_windows_in_reverse_order_assemble_the_declaration(tmp_path):
    """#186's tracer, taken at the instant of the read: two pieces of one declaration, printed out
    of order, are one observation of the whole declaration -- its own source, its one symbol
    proof -- and the ranges it kept are the two pieces, so the read stays traceable to what was
    really shown."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    found, record = multi_reads(tmp_path, root, [
        ("sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n", ""),
        ("sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n", "")])
    (position, read), = found
    assert (position, read["path"]) == (2, "source.py")
    unit = read["record"]
    assert unit["partial"] is True and "proof" not in unit
    assert unit["content"] == BETA
    assert unit["version"] == hashlib.sha256(SOURCE.encode("utf-8")).hexdigest()
    assert sorted(unit["symbols"]) == ["beta"]
    assert unit["observed"] == {"reads": [{"offset": 9, "lines": 2}, {"offset": 11, "lines": 2}],
                                "total_lines": TOTAL_LINES}
    assert record == lane_record(observations=1, assembled=1, fragments=2)


def test_three_overlapping_windows_keep_one_copy_of_the_shared_lines(tmp_path):
    """Pieces a `sed` window repeated are one declaration, not doubled code: each piece keeps
    the range it really returned, and the source the observation carries is the declaration's
    own -- so the proposer reads the shared lines once."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    found, record = multi_reads(tmp_path, root, [
        ("sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n", ""),
        ("sed -n '10,11p' source.py", f"{DOC}\n{BODY}\n", ""),
        ("sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n", "")])
    (position, read), = found
    unit = read["record"]
    assert unit["content"] == BETA
    assert unit["observed"]["reads"] == [{"offset": 9, "lines": 2}, {"offset": 10, "lines": 2},
                                         {"offset": 11, "lines": 2}]
    assert record == lane_record(observations=1, assembled=1, fragments=3)


def test_a_window_without_the_signature_is_still_part_of_the_declaration(tmp_path):
    """A body printed on its own designates nothing by itself, but every line of it belongs to
    one declaration: the def line read later completes it, and the two pieces are one
    observation -- there is no rule that a piece must carry a signature."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    found, record = multi_reads(tmp_path, root, [
        ("sed -n '10,12p' source.py", f"{DOC}\n{BODY}\n{RETURN}\n", ""),
        ("sed -n '9,9p' source.py", f"{SIGNATURE}\n", "")])
    (position, read), = found
    assert (position, read["record"]["content"], sorted(read["record"]["symbols"])) == (
        2, BETA, ["beta"])
    assert read["record"]["observed"]["reads"] == [{"offset": 9, "lines": 1},
                                                   {"offset": 10, "lines": 3}]
    assert record == lane_record(observations=1, assembled=1, fragments=2)


def test_a_line_no_window_covered_refuses_the_assembly(tmp_path):
    """The whole point: the fold verifies and never fills a gap. Two windows that leave one line
    of the declaration unseen prove nothing, and the refusal says which rule they broke."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    found, record = multi_reads(tmp_path, root, [
        ("sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n", ""),
        ("sed -n '12,12p' source.py", f"{RETURN}\n", "")])
    assert found == []
    assert record == lane_record(fragments=2, refused={"uncovered-line": 1})


def test_the_windows_of_two_versions_never_assemble(tmp_path):
    """A capture names the version its window was read on: the same declaration seen in pieces
    across an edit of the file is not one observation, because the two windows proved two
    versions -- each line the union would have covered stays uncovered in both."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    entries, effects = shell_calls([
        ("sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n", ""),
        ("sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n", "")])
    captures_before = hook_captures(tmp_path, root, effects[:1])
    (root / "source.py").write_text(SOURCE.replace("value + 1", "value + 41"))   # outside beta
    captures_after = hook_captures(tmp_path, root, effects[1:])
    session = unified_session(tmp_path / "session", entries, effects)
    # two versions of one file: two groups, each with half the declaration, and no unit
    captures = _merge_captures(tmp_path, [captures_before, captures_after])
    record = {}
    assert reads(records(session, host="vibe"), root, host="vibe", captures=captures,
                 recovery=record) == []
    assert record == lane_record(fragments=2, refused={"uncovered-line": 2})


def _merge_captures(tmp_path, directories):
    """One capture directory carrying what several hook calls recorded, as one session's does."""
    store = Store(str(tmp_path / f"captures{next(_SESSIONS)}"))
    entries, refused = [], []
    for directory in directories:
        document = json.loads((Path(directory) / "index.json").read_text())
        entries += document.get("captures") or []
        refused += document.get("refusals") or []
    target = session_dir(store, "merged")
    target_path = Path(target)
    target_path.mkdir(parents=True, exist_ok=True)
    (target_path / "index.json").write_text(json.dumps({"captures": entries, "refusals": refused}))
    return target


def test_a_window_two_declarations_answer_to_is_ambiguous(tmp_path):
    """A line the file repeats in two declarations designates neither, however detailed the rest
    of the reading: the capture refuses it rather than choosing the assembly it would complete,
    and the lines it would have covered stay uncovered."""
    root = tmp_path / "repo"
    root.mkdir()
    shared = "    total = value * 2"
    (root / "source.py").write_text(f"def alpha(value):\n{shared}\n    return total\n"
                                    f"\n\ndef beta(value):\n{shared}\n    return total\n")
    found, record = multi_reads(tmp_path, root, [
        ("sed -n '6,6p' source.py", "def beta(value):\n", ""),
        ("grep -n total source.py", f"{shared}\n", "")])
    assert found == []
    assert record == lane_record(fragments=1, refused={"ambiguous-declaration": 1,
                                                      "uncovered-line": 1})


def test_the_same_window_in_two_files_assembles_neither(tmp_path):
    """Two files carrying the same code is two identities: a text that completes a declaration
    in both says neither, exactly as a declaration spelled identically twice does."""
    root = tmp_path / "repo"
    root.mkdir()
    for name in ("a.py", "b.py"):
        (root / name).write_text(SOURCE)
    entries = [message("user", [{"type": "text", "text": "show me beta"}])]
    effects = []
    for number, printed in enumerate((f"{SIGNATURE}\n{DOC}\n", f"{BODY}\n{RETURN}\n")):
        call_id = f"call_{number}"
        entries += [message("assistant", [{"type": "tool_call", "id": call_id, "name": "viewer",
                                           "arguments": {"raw": json.dumps({"files": ["a.py",
                                                                                     "b.py"]})}}]),
                    message("tool", [{"type": "text", "text": ""}], tool_call_id=call_id,
                            outcome="success")]
        effects.append(tool_effect(call_id, "some_mcp.viewer",
                                   {"files": ["a.py", "b.py"], "from": "beta"},
                                   {"content": printed, "file": "a.py"}))
    found, record = lane_of(tmp_path, root, entries, effects)
    assert found == []
    assert record == lane_record(refused={"ambiguous-declaration": 2})


def test_windows_read_in_two_attested_roots_never_assemble(tmp_path):
    """A proof is relative to the root it was read in: a declaration whose windows land in two
    checkouts of one repository is citable against neither, so the assembly is refused by name
    rather than pinned on the checkout that would make it convenient."""
    from tokeneconomizer.knowledge.provenance import Scope
    root, other = tmp_path / "repo", tmp_path / "worktree"
    root.mkdir()
    other.mkdir()
    for checkout in (root, other):
        (checkout / "source.py").write_text(SOURCE)
    # the other checkout differs outside `beta`, so each window locates in one of the two only
    (other / "source.py").write_text(SOURCE.replace("import os", "import sys"))
    entries, effects = shell_calls([
        (f"sed -n '9,10p' {root / 'source.py'}", f"{SIGNATURE}\n{DOC}\n", ""),
        (f"sed -n '11,12p' {other / 'source.py'}", f"{BODY}\n{RETURN}\n", "")])
    session = unified_session(tmp_path / "session", entries, effects)
    captures = hook_captures(tmp_path, root, effects, scope=Scope(root, (other,)))
    record = {}
    assert reads(records(session, host="vibe"), root, host="vibe", scope=Scope(root, (other,)),
                 captures=captures, recovery=record) == []
    assert record == lane_record(refused={"cross-root": 1})


def test_the_windows_of_two_sessions_never_assemble(tmp_path):
    """A capture belongs to the session whose hook took it: two sessions that each showed half of
    one declaration prove nothing, because neither fold can see the other's window."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    half = [bash_effect("call_1", "sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n")]
    found, record = recovered_units(tmp_path, root, half)
    assert found == [] and record == lane_record(fragments=1, refused={"uncovered-line": 1})
    rest = [bash_effect("call_1", "sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n")]
    found, record = recovered_units(tmp_path, root, rest)
    assert found == [] and record == lane_record(fragments=1, refused={"uncovered-line": 1})


# ---- the reference path gains nothing, and the rule is the text's, not the tool's -----------

def read_effect(call_id, root, content, offset=0, lines=1, path="source.py", **fields):
    """A settled `file_system.read_file` call: the tool's own structured result, byte-exact."""
    data = Path(root, path).read_bytes()
    structured = {"content": content, "path": str(Path(root) / path), "offset": offset,
                  "lines_read": lines, "total_lines": len(data.decode("utf-8").splitlines()),
                  "was_truncated": False, "file_size_bytes": len(data)}
    structured.update(fields)
    return tool_effect(call_id, "file_system.read_file",
                       {"path": path, "offset": offset, "limit": lines}, structured)


def read_entries(call_id="call_1"):
    """A one-prompt session whose only call is the read tool."""
    return [message("user", [{"type": "text", "text": "read source.py"}]),
            message("assistant", [{"type": "tool_call", "id": call_id, "name": "read_file",
                                   "arguments": {"raw": json.dumps({"path": "source.py"})}}]),
            message("tool", [{"type": "text", "text": ""}], tool_call_id=call_id,
                    outcome="success")]


def test_a_read_the_host_already_answers_gains_no_observation_and_keeps_its_place(tmp_path):
    """The lane is additive on the session's own reads: the result a reader already answered is
    never read again, so a session that also printed a fragment yields exactly what it yielded
    before -- same position, same unit, same ref."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    read = read_effect("call_1", root, SOURCE, 0, TOTAL_LINES)
    fragment = bash_effect("call_2", "grep -n total source.py", "11:    total = value * 2\n")
    entries = read_entries() + [message("tool", [{"type": "text", "text": ""}],
                                       tool_call_id="call_2", outcome="success")]
    directory = unified_session(tmp_path / "session", entries, [read, fragment])
    captures = hook_captures(tmp_path, root, [read, fragment])
    (_position, observed), = reads(records(directory, host="vibe"), root, host="vibe",
                                  captures=captures)
    assert observed["record"]["proof"]["path"] == "source.py"   # still the whole file
    session = session_unit(directory, root, "s0", host="vibe", captures=captures)
    assert [(unit["path"], bool(unit.get("partial")), unit["refs"])
            for unit in session["units"]] == [("source.py", False, ["s0/0.0"])]


def test_the_same_rule_learns_a_tool_the_reader_has_no_shape_for(tmp_path):
    """One rule for every tool: a result that shows a whole declaration and names the file some
    other way than the read shape is the lane's, exactly as a shell's stdout is. The read shape
    itself stays the reader's -- a window it refused stays refused, capture or nothing -- so the
    reference path's own decisions are never revisited."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    viewer = tool_effect("call_1", "some_mcp.viewer",
                         {"target": {"file": "source.py"}, "start": 9},
                         {"content": BETA + "\n", "file": "source.py"})
    (position, read), = vibe_reads(tmp_path, root, [viewer], read_entries())
    assert (position, read["path"]) == (2, "source.py")
    assert read["record"]["partial"] is True
    assert sorted(read["record"]["symbols"]) == ["beta"]
    assert read["record"]["content"] == BETA


# ---- end to end: a shell shows a symbol, the cycle learns it, a mention delivers it ---------

CLAIM = "Beta doubles its argument and returns the total"
INJECTION = "source.py's beta doubles its argument and returns the total"
COMMAND = "awk 'NR>=9 && NR<=12' source.py"


def hook_tool_calls(enabled, repo, effects, sid):
    """The PostToolUse calls a session's tool results really make, in order: where the capture is
    taken, and the only place the lane's evidence comes from."""
    for effect in effects:
        call(enabled, dict(post_tool(effect, sid), cwd=str(repo)), "vibe")


def learn_from_a_shell(tmp_path, env, repo, monkeypatch, candidates, sessions=("s0", "s1")):
    """Each finished Vibe session asks for `beta` with a command no reader knows, and the shell
    prints the whole declaration: two folds meet the shared proposer's cadence once."""
    from tokeneconomizer.plugin import sidecall
    Path(repo, "source.py").write_text(SOURCE)
    prompts = []

    def runner(prompt, model):
        prompts.append(prompt)
        return json.dumps({"extractors": [], "facts": list(candidates)}), 5

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    for name in sessions:
        effects = [bash_effect("call_1", COMMAND, BETA + "\n")]
        directory = unified_session(tmp_path / f"vibe-{name}", session_entries(COMMAND),
                                    effects, sid=name)
        hook_tool_calls(enabled, repo, effects, name)
        run_session(enabled, repo, name, str(directory), host="vibe")
    return enabled, prompts


def mention_call(enabled, repo, sid, command="grep -n beta source.py"):
    """A tool call whose text names the file the learned symbol lives in."""
    return call(enabled, {
        "hook_event_name": "post_tool", "session_id": sid, "cwd": str(repo),
        "tool_name": "file_system.bash", "tool_call_id": "call_9",
        "tool_input": {"timeout": 120, "command": command}, "tool_status": "success",
        "tool_output": {"command": command, "returncode": 0, "stderr": "", "stdout": "",
                        "timed_out": False, "was_truncated": False}}, "vibe")


def stage_of(env, repo):
    from tokeneconomizer.knowledge.stage import Knowledge
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import Vibe
    ctx = LiveContext.build(Vibe(), str(repo), env)
    stage = Knowledge.load(ctx.repo.key, ctx.mech_dir)
    stage.workspace = str(repo)
    return stage


PIECES = [("sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n"),
          ("sed -n '9,9p' source.py", f"{SIGNATURE}\n"),
          ("sed -n '10,10p' source.py", f"{DOC}\n")]


def learn_from_fragments(tmp_path, env, repo, monkeypatch, candidates):
    """Two finished Vibe sessions read `beta` in pieces, one of them out of order and repeating a
    line: the shared proposer's cadence is met once, over one assembled symbol."""
    from tokeneconomizer.plugin import sidecall
    Path(repo, "source.py").write_text(SOURCE)
    prompts = []

    def runner(prompt, model):
        prompts.append(prompt)
        return json.dumps({"extractors": [], "facts": list(candidates)}), 5

    monkeypatch.setattr(sidecall, "runner_for", lambda *a, **kw: runner)
    enabled = dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    for name, steps in (("s0", [PIECES[0], PIECES[1], PIECES[2]]),
                        ("s1", [PIECES[2], PIECES[1], PIECES[0], PIECES[1]])):
        entries, effects = shell_calls([(command, printed, "") for command, printed in steps])
        directory = unified_session(tmp_path / f"vibe-{name}", entries, effects, sid=name)
        hook_tool_calls(enabled, repo, effects, name)
        run_session(enabled, repo, name, str(directory), host="vibe")
    return enabled, prompts


def test_a_symbol_assembled_from_fragments_is_proposed_admitted_and_delivered(
        tmp_path, env, repo, monkeypatch):
    """#186's chain, end to end, now proved by the captures the hook takes: a Session of several
    reads, a Knowledge Digest whose catalogue shows the assembled declaration once -- with the
    ranges of the pieces that proved it -- a fake proposer's candidacy on the ref the assembly
    took, a Knowledge Contract re-verified against the file, and delivery after a mention."""
    candidate = {"id": "beta-total", "claim": CLAIM, "injection": INJECTION,
                 "sources": [{"ref": "s1/0.0", "symbol": "beta"}], "detector": {"kind": "proof"}}
    enabled, prompts = learn_from_fragments(tmp_path, env, repo, monkeypatch, [candidate])
    assert len(prompts) == 1                      # the fake proposer, once, on the cadence
    (entry,) = knowledge_digest(prompts[0])["excerpts"]
    assert (entry["path"], entry["symbols"], entry["text"]) == ("source.py", ["beta"], BETA)
    assert entry["refs"] == ["s0/0.0", "s1/0.0"]  # one entry: the same declaration assembled
    assert entry["observed_lines"] == "9-9, 10-10, 11-12 of 17"
    assert "def alpha" not in prompts[0]
    (fact,) = stage_of(enabled, repo).facts.values()
    assert (fact.claim, fact.state) == (CLAIM, "ACTIVE")
    (proof,) = fact.spec["proof"]
    assert (proof["kind"], proof["symbol"], proof["path"]) == ("symbol", "beta", "source.py")
    # Which pieces of the file the symbol was proved from travels with the contract.
    assert fact.spec["provenance"]["observed"] == {
        "source.py": {"reads": [{"offset": 9, "lines": 1}, {"offset": 10, "lines": 1},
                                {"offset": 11, "lines": 2}], "total_lines": TOTAL_LINES}}
    assert INJECTION in json.dumps(mention_call(enabled, repo, "later"))
    assert mention_call(enabled, repo, "later") == {}          # once per session
    # The assembly is the code's, not the transcript's: an edit to it ends the delivery.
    Path(repo, "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    assert INJECTION not in json.dumps(mention_call(enabled, repo, "edited"))


def test_an_assembly_the_session_budget_evicts_is_not_citable(tmp_path):
    """An assembled declaration is charged like any other observation: when it does not fit its
    session's 16 000 characters it is not retained, so the ref it would have taken resolves to
    nothing and admits nothing."""
    from tokeneconomizer.knowledge.digest import BUDGET, Digest
    root = tmp_path / "repo"
    root.mkdir()
    body = "".join(f"    line_{number} = {number}\n" for number in range(900))
    source = f"def beta(value):\n{body}    return value\n"
    assert len(source) > BUDGET
    (root / "source.py").write_text(source)
    unit, record = assembled_unit(tmp_path, root, [
        ("sed -n '1,1p' source.py", "def beta(value):\n", ""),
        ("sed -n '2,900p' source.py", f"{body}    return value\n", "")])
    digest = Digest()
    digest.absorb(unit)
    assert record == lane_record(observations=1, assembled=1, fragments=2)
    assert digest.retained() is False
    assert digest.view()["excerpts"] == []
    assert digest.evidence({"ref": "s0/0.0", "symbol": "beta"}, root)[3] == "out-of-digest"


def test_the_measures_name_the_symbols_of_units_the_budget_evicted(tmp_path):
    """A caller that measures a fold is told which declarations the session's reads stated, over
    every unit it BUILT -- so a symbol the budget threw away is still named where the fold reports
    it (#174). Reading the names off the retained units alone would report the evicted declaration
    as if nothing had been observed at all."""
    from tokeneconomizer.knowledge.digest import BUDGET
    root = tmp_path / "repo"
    root.mkdir()
    body = "".join(f"    line_{number} = {number}\n" for number in range(900))
    source = f"def beta(value):\n{body}    return value\n"
    assert len(source) > BUDGET
    (root / "source.py").write_text(source)
    entries, effects = shell_calls([("sed -n '1,900p' source.py", source, "")])
    session = unified_session(tmp_path / "session", entries, effects)
    captures = hook_captures(tmp_path, root, effects)
    measures = {}
    unit = session_unit(session, root, "s0", host="vibe", captures=captures, measures=measures)
    assert unit["units"] == [] and measures["retained"] == 0      # nothing fits the budget
    assert measures["symbols"] == ["beta"] and measures["units"] == 1
    assert measures["evicted"] == ["s0/0.0"]


def test_a_symbol_a_shell_printed_is_proposed_admitted_and_delivered(
        tmp_path, env, repo, monkeypatch):
    """The ticket's chain in one test: Session, Knowledge Digest, a fake proposer's candidacy,
    a verified Knowledge Contract, and delivery after a mention -- with no Bash parser and no
    paid model call anywhere in it."""
    candidate = {"id": "beta-total", "claim": CLAIM, "injection": INJECTION,
                 "sources": [{"ref": "s1/0.0", "symbol": "beta"}], "detector": {"kind": "proof"}}
    enabled, prompts = learn_from_a_shell(tmp_path, env, repo, monkeypatch, [candidate])
    assert len(prompts) == 1                      # the fake proposer, once, on the cadence
    (entry,) = knowledge_digest(prompts[0])["excerpts"]
    assert (entry["path"], entry["symbols"], entry["text"]) == ("source.py", ["beta"], BETA)
    assert entry["refs"] == ["s0/0.0", "s1/0.0"]  # the same declaration, one catalogue entry
    assert "def alpha" not in prompts[0]
    (fact,) = stage_of(enabled, repo).facts.values()
    assert (fact.claim, fact.state) == (CLAIM, "ACTIVE")
    (proof,) = fact.spec["proof"]
    assert (proof["kind"], proof["symbol"], proof["path"]) == ("symbol", "beta", "source.py")
    assert fact.spec["provenance"]["observed"] == {
        "source.py": {"reads": [{"offset": 9, "lines": 4}], "total_lines": TOTAL_LINES}}
    assert INJECTION in json.dumps(mention_call(enabled, repo, "later"))
    assert mention_call(enabled, repo, "later") == {}          # once per session
    # the contract is re-verified at delivery: a change to the declaration ends it
    Path(repo, "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    assert INJECTION not in json.dumps(mention_call(enabled, repo, "edited"))


def test_the_fold_record_measures_one_window_and_assembled_symbols_apart(tmp_path, env, repo):
    """The fold row says what the lane did, and the two kinds of observation are counted apart:
    a session that printed a declaration whole measures one `whole` and no assembly, however
    many windows it looked at on the way."""
    Path(repo, "source.py").write_text(SOURCE)
    enabled = dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    entries, effects = shell_calls([(COMMAND, BETA + "\n", "")], prompt="what does beta do?")
    whole = unified_session(tmp_path / "vibe-whole", entries, effects, sid="s0")
    hook_tool_calls(enabled, repo, effects, "s0")
    run_session(enabled, repo, "s0", str(whole), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert row["knowledge"]["recovered"] == lane_record(observations=1, whole=1)
    entries, effects = shell_calls([
        ("sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n", ""),
        ("sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n", "")])
    assembled = unified_session(tmp_path / "vibe-assembled", entries, effects, sid="s1")
    hook_tool_calls(enabled, repo, effects, "s1")
    run_session(enabled, repo, "s1", str(assembled), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert row["knowledge"]["recovered"] == lane_record(observations=1, assembled=1, fragments=2)


def test_the_fold_record_names_what_the_lane_refused(tmp_path, env, repo):
    """The diagnostics are additive: a fold whose lane attempted something carries its named
    refusals -- the hook's own reasons and the fold's -- a fold whose results a reader already
    answered carries no key at all, and a fold with Knowledge off writes the row it always wrote.
    """
    (Path(repo) / "notes.rb").write_text("def beta(value)\n  value * 2\nend\n")
    enabled = dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    effects = [bash_effect("call_1", "cat notes.rb", "def beta(value)\n  value * 2\nend\n")]
    refused = unified_session(tmp_path / "vibe-refused", session_entries("cat notes.rb"),
                              effects, sid="s0")
    hook_tool_calls(enabled, repo, effects, "s0")
    run_session(enabled, repo, "s0", str(refused), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert row["knowledge"]["recovered"] == lane_record(
        refused={"unsupported-language": 1})
    (Path(repo) / "source.py").write_text(SOURCE)
    read = unified_session(tmp_path / "vibe-read", read_entries(),
                           [read_effect("call_1", repo, SOURCE, 0, TOTAL_LINES)], sid="s1")
    hook_tool_calls(enabled, repo, [read_effect("call_1", repo, SOURCE, 0, TOTAL_LINES)], "s1")
    run_session(enabled, repo, "s1", str(read), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert "recovered" not in row["knowledge"]      # nothing was presented to the lane
    off = unified_session(tmp_path / "vibe-off", session_entries("cat notes.rb"),
                          effects, sid="s2")
    hook_tool_calls(dict(enabled, TE_KNOWLEDGE="off"), repo, effects, "s2")
    run_session(dict(enabled, TE_KNOWLEDGE="off"), repo, "s2", str(off), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert "knowledge" not in row


def test_a_session_recorded_without_the_capture_names_it_in_the_fold_record(tmp_path, env, repo):
    """The 36 archived sessions have no captures, so their folds add no observation and say why:
    the row carries `capture-missing`, and the absence is named rather than filled from the tree
    the fold happens to see."""
    Path(repo, "source.py").write_text(SOURCE)
    enabled = dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    entries, effects = shell_calls([(COMMAND, BETA + "\n", "")])
    directory = unified_session(tmp_path / "vibe-uncaptured", entries, effects, sid="s0")
    run_session(enabled, repo, "s0", str(directory), host="vibe")   # no PostToolUse call at all
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert row["knowledge"]["recovered"] == lane_record(refused={"capture-missing": 1})
    assert stage_of(enabled, repo).facts == {}


# ---- what the agent said between the reads travels with the symbol they assembled -------------

def test_comments_written_between_the_reads_reach_the_assembled_symbol(tmp_path):
    """The proposer reads one symbol and everything the agent concluded while it looked: what it
    wrote after the first piece, then after the second, in that order, each about the read the
    pieces became -- and a sentence written twice is one entry with its two occurrences, never
    two entries that would read as two findings."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    unit, record = assembled_unit(tmp_path, root, [
        ("sed -n '11,12p' source.py", f"{BODY}\n{RETURN}\n", ""),
        ("sed -n '9,9p' source.py", f"{SIGNATURE}\n", "beta multiplies by two"),
        ("sed -n '10,10p' source.py", f"{DOC}\n", "its signature takes one value"),
        ("grep -n return source.py", f"{RETURN}\n", "beta multiplies by two")])
    digest = Digest()
    digest.absorb(unit)
    view = digest.view()
    assert record == lane_record(observations=1, assembled=1, fragments=4)
    assert [(comment["text"], comment["refs"], comment["occurrences"])
            for comment in view["comments"]] == [
        ("beta multiplies by two", ["s0/0.0"], 2),
        ("its signature takes one value", ["s0/0.0"], 1)]
    first, _second = view["comments"]
    # The two occurrences keep the order they were written in, never a set's.
    assert [entry["position"] for entry in first["provenance"]] == [3, 7]
    # One catalogue entry for the declaration, never one per fragment.
    assert [(entry["path"], entry["refs"], entry["symbols"], entry["text"])
            for entry in view["excerpts"]] == [("source.py", ["s0/0.0"], ["beta"], BETA)]


def test_a_detailed_comment_never_completes_a_refused_assembly(tmp_path):
    """A comment is untrusted data and no evidence: however much the agent wrote about the
    missing line, the session retains no observation, the proposer is shown no comment about
    it, and a candidacy citing it cannot leave the digest."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    unit, record = assembled_unit(tmp_path, root, [
        ("sed -n '9,10p' source.py", f"{SIGNATURE}\n{DOC}\n",
         "the last line is `return total`, which multiplies then subtracts one"),
        ("sed -n '12,12p' source.py", f"{RETURN}\n", "")])
    digest = Digest()
    digest.absorb(unit)
    assert record == lane_record(fragments=2, refused={"uncovered-line": 1})
    assert digest.retained() is False
    assert digest.view()["excerpts"] == [] and digest.view()["comments"] == []
    assert digest.evidence({"ref": "s0/0.0", "symbol": "beta"}, root)[3] == "out-of-digest"


def recovered_session(tmp_path, root):
    """A session whose only call printed `beta` whole, as the fold reads it."""
    effects = [bash_effect("call_1", COMMAND, BETA + "\n")]
    session = unified_session(tmp_path / f"session{next(_SESSIONS)}", session_entries(COMMAND),
                              effects)
    captures = hook_captures(tmp_path, root, effects)
    return session_unit(session, root, "s0", host="vibe", captures=captures)


def test_a_recovered_unit_is_a_partial_unit_and_a_symbol_is_its_only_contract(tmp_path):
    """Reusing the partial shape is what forbids a file proof: the digest refuses a citation
    that names no symbol, and the unit it does prove is a symbol of the current version."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    digest = Digest()
    digest.absorb(recovered_session(tmp_path, root))
    assert digest.evidence({"ref": "s0/0.0"}, root)[3] == "partial-needs-symbol"
    evidence, session, origin, reason = digest.evidence({"ref": "s0/0.0", "symbol": "beta"}, root)
    assert (session, Path(origin), reason) == ("s0", root.resolve(), None)
    assert (evidence["kind"], evidence["symbol"]) == ("symbol", "beta")
    assert digest.evidence({"ref": "s0/0.0", "symbol": "alpha"}, root)[3] == "symbol-not-observed"


def test_a_refused_declaration_leaves_the_digest_with_nothing_to_cite(tmp_path):
    """A refusal is not a weaker observation: a window that located nowhere at the instant it was
    shown is kept as its reason, the session keeps no unit at all, and there is nothing a
    candidacy could cite."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
    # the shell printed a version this file no longer holds: the capture says so, by name
    (root / "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    digest = Digest()
    digest.absorb(recovered_session(tmp_path, root))
    assert digest.retained() is False
    assert digest.view()["excerpts"] == []
    assert digest.evidence({"ref": "s0/0.0", "symbol": "beta"}, root)[3] == "out-of-digest"


def test_a_recovered_unit_is_kept_with_the_digest_state_and_needs_no_store_of_its_own(tmp_path):
    """The lane's limits: it reads the session it is folding. An earlier session's declaration
    is evidence through the digest unit it became -- saved and restored with the digest, under
    the budget that already applies -- not through a second pass over that session."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    digest = Digest()
    digest.absorb(recovered_session(tmp_path, root))
    restored = Digest.restore(json.loads(json.dumps(digest.state())))
    (entry,) = restored.view()["excerpts"]
    assert (entry["path"], entry["symbols"], entry["text"]) == ("source.py", ["beta"], BETA)
    assert restored.evidence({"ref": "s0/0.0", "symbol": "beta"}, root)[3] is None
