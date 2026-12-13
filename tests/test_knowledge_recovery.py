"""Code the conversation actually presented, as Knowledge's evidence, whatever the tool was.

Knowledge used to learn only from a read its host's own reader recognised by tool name, so a
declaration printed by an unrecognised tool -- a shell `sed`, another agent's viewer -- yielded
no observation at all. This file is the additive lane that starts from the text instead: a
settled tool result whose own record presents a complete declaration of a current file is an
observation, and a fragment, an older version, an ambiguous identity or a truncated result is
refused with a named reason. The proof is the text equality against the declaration Tree-sitter
finds in the file at the attested root; the disk locates and verifies, and never supplies code
the conversation did not present.

Nothing here asserts the matcher's internals: the units and refs the digest presents, the named
refusals the fold record carries, the admission outcome and the delivered text are the surface.
"""
import hashlib
import itertools
import json
from pathlib import Path

from fixtures import knowledge_digest, unified_session
from tokeneconomizer.knowledge.digest import session_unit
from tokeneconomizer.knowledge.observation import reads, records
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


def vibe_reads(tmp_path, root, effects, entries=None, **kwargs):
    """The observations one unified session yields; each call writes its own session directory."""
    session = unified_session(tmp_path / f"session{next(_SESSIONS)}", entries or session_entries(),
                              effects)
    return reads(records(session, host="vibe"), root, host="vibe", **kwargs)


# ---- what the conversation presented is the evidence ----------------------------------------

def test_a_declaration_a_shell_printed_is_an_observation_of_that_declaration(tmp_path):
    """The lane's tracer: no reader recognises the tool, and the declaration it printed is a
    partial observation of one whole declaration -- its own text, its own symbol proof -- and
    never a file proof."""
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


def recovered_units(tmp_path, root, effects, entries=None):
    """The observations one session yields through the lane, and the record of its refusals."""
    record = {}
    return vibe_reads(tmp_path, root, effects, entries, recovery=record), record


# ---- what is refused, and by which name -----------------------------------------------------

def test_a_fragment_or_a_line_numbered_print_matches_no_declaration(tmp_path):
    """The excerpt is never completed from the disk: a window that stops mid-declaration, and
    a print a reader numbered, are both refused -- and named."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    for printed in (BETA.rsplit("\n", 1)[0],          # the declaration minus its last line
                    "9:def beta(value):\n10:    return 1\n",     # a shell's line numbers
                    BETA + "\n\n    return total\n"):            # the declaration, then more
        effects = [bash_effect("call_1", "sed -n '9,12p' source.py", printed)]
        assert recovered_units(tmp_path, root, effects) == (
            [], {"observations": 0, "refused": {"partial-declaration": 1}})


def test_a_declaration_whose_current_version_differs_is_refused(tmp_path):
    """The file's version is what the presented text must equal: an older line, however small
    the change, proves nothing, and no hash of the presented text stands in for the file's."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE.replace("value * 2", "value * 3"))
    effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], {"observations": 0, "refused": {"partial-declaration": 1}})


def test_two_declarations_spelled_identically_designate_neither(tmp_path):
    """An identical text is two identities, in one file or across two: the lane refuses it
    rather than picking the one that would make the proof convenient."""
    root = tmp_path / "repo"
    root.mkdir()
    twin = "def beta(value):\n    return value * 2"
    (root / "source.py").write_text(f"{twin}\n\n\n{twin}\n")
    effects = [bash_effect("call_1", "cat source.py", twin + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], {"observations": 0, "refused": {"ambiguous-declaration": 1}})
    # two files carrying it: both hinted, so which one the result showed is not knowable
    (root / "a.py").write_text(f"{twin}\n")
    (root / "b.py").write_text(f"{twin}\n")
    effects = [bash_effect("call_1", "cat a.py b.py", twin + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], {"observations": 0, "refused": {"ambiguous-declaration": 1}})


def test_a_declaration_whose_qualified_name_the_file_repeats_is_ambiguous(tmp_path):
    """`read` twice in one module is one name for two identities: no proof of it could be
    verified afterwards, so the lane refuses it rather than building one."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text("def read():\n    return 1\n\n\ndef read():\n    return 2\n")
    effects = [bash_effect("call_1", "sed -n '1,2p' source.py", "def read():\n    return 1")]
    assert recovered_units(tmp_path, root, effects) == (
        [], {"observations": 0, "refused": {"ambiguous-declaration": 1}})


def test_a_language_no_grammar_reads_gets_no_file_proof(tmp_path):
    """The strict variant's rule: an unsupported language is diagnosed, and the fact that the
    whole file was printed changes nothing -- there is no fallback to the file."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "notes.rb").write_text("def beta(value)\n  value * 2\nend\n")
    effects = [bash_effect("call_1", "cat notes.rb", "def beta(value)\n  value * 2\nend\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], {"observations": 0, "refused": {"unsupported-language": 1}})


def test_a_file_that_does_not_parse_or_declares_nothing_gets_no_file_proof(tmp_path):
    """Both refusals are named and neither yields an observation: a parse failure is an
    impossibility of analysis, and a module of statements declares no symbol."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "broken.py").write_text("def beta(value):\n    return value +\n")
    assert recovered_units(tmp_path, root, [bash_effect(
        "call_1", "cat broken.py", "def beta(value):\n    return value +\n")]) == (
        [], {"observations": 0, "refused": {"unparsed-file": 1}})
    (root / "plain.py").write_text("VALUE = 1\nOTHER = VALUE + 1\n")
    assert recovered_units(tmp_path, root, [bash_effect(
        "call_1", "cat plain.py", "VALUE = 1\nOTHER = VALUE + 1\n")]) == (
        [], {"observations": 0, "refused": {"no-declaration": 1}})


def test_a_truncated_or_timed_out_result_is_never_trusted_whole(tmp_path):
    """The tool's own cut is the one thing the text cannot show: a result that says it was
    truncated or timed out is refused whether or not the declaration looks complete."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    for fields in ({"was_truncated": True}, {"timed_out": True}):
        effects = [bash_effect("call_1", "sed -n '9,12p' source.py", BETA + "\n", **fields)]
        assert recovered_units(tmp_path, root, effects) == (
            [], {"observations": 0, "refused": {"truncated-output": 1}})


def test_a_result_that_names_no_path_is_refused(tmp_path):
    """The text alone cannot locate a file: with no path-like token in the call or its output
    there is nothing to verify against, and the lane does not search the repository for one."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / "source.py").write_text(SOURCE)
    effects = [bash_effect("call_1", "echo", BETA + "\n")]
    assert recovered_units(tmp_path, root, effects) == (
        [], {"observations": 0, "refused": {"no-path-hint": 1}})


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
        [], {"observations": 0, "refused": {"unattested-path": 1}})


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
        [], {"observations": 0, "refused": {"unattested-output": 1}})


def test_a_hint_is_proved_against_the_root_it_really_names(tmp_path):
    """Two checkouts of one repository are two files: the lane proves the declaration against the
    root the hint names, keeps that root on the observation, and recovers nothing from a root the
    caller did not attest."""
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
    (position, read), = reads(events, root, host="vibe", scope=Scope(root, (other,)))
    assert (position, read["path"], Path(read["origin"])) == (2, "source.py", other.resolve())
    assert read["record"]["content"] == printed.strip("\n")
    assert reads(events, root, host="vibe", scope=Scope(root)) == []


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
    (_position, observed), = reads(records(directory, host="vibe"), root, host="vibe")
    assert observed["record"]["proof"]["path"] == "source.py"   # still the whole file
    session = session_unit(directory, root, "s0", host="vibe")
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
        directory = unified_session(tmp_path / f"vibe-{name}", session_entries(COMMAND),
                                    [bash_effect("call_1", COMMAND, BETA + "\n")], sid=name)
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


def test_the_fold_record_names_what_the_lane_refused(tmp_path, env, repo):
    """The diagnostics are additive: a fold whose lane attempted something carries its named
    refusals, a fold whose results a reader already answered carries no key at all, and a fold
    with Knowledge off writes the row it always wrote."""
    (Path(repo) / "notes.rb").write_text("def beta(value)\n  value * 2\nend\n")
    enabled = dict(env, TE_KNOWLEDGE="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    refused = unified_session(tmp_path / "vibe-refused", session_entries("cat notes.rb"),
                              [bash_effect("call_1", "cat notes.rb",
                                           "def beta(value)\n  value * 2\nend\n")], sid="s0")
    run_session(enabled, repo, "s0", str(refused), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert row["knowledge"]["recovered"] == {"observations": 0,
                                             "refused": {"unsupported-language": 1}}
    (Path(repo) / "source.py").write_text(SOURCE)
    read = unified_session(tmp_path / "vibe-read", read_entries(),
                           [read_effect("call_1", repo, SOURCE, 0, TOTAL_LINES)], sid="s1")
    run_session(enabled, repo, "s1", str(read), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert "recovered" not in row["knowledge"]      # nothing was presented to the lane
    off = unified_session(tmp_path / "vibe-off", session_entries("cat notes.rb"),
                          [bash_effect("call_1", "cat notes.rb",
                                       "def beta(value)\n  value * 2\nend\n")], sid="s2")
    run_session(dict(enabled, TE_KNOWLEDGE="off"), repo, "s2", str(off), host="vibe")
    row = store_for(enabled, repo, "vibe").read_lines("ledger.jsonl")[-1]
    assert "knowledge" not in row


# ---- the digest keeps it, and only a symbol can cite it ------------------------------------

def recovered_session(tmp_path, root):
    """A session whose only call printed `beta` whole, as the fold reads it."""
    session = unified_session(tmp_path / f"session{next(_SESSIONS)}", session_entries(COMMAND),
                              [bash_effect("call_1", COMMAND, BETA + "\n")])
    return session_unit(session, root, "s0", host="vibe")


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
    """A refusal is not a weaker observation: the session keeps no unit at all, so the proposer
    is given no context and there is nothing a candidacy could cite."""
    from tokeneconomizer.knowledge.digest import Digest
    root = tmp_path / "repo"
    root.mkdir()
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
