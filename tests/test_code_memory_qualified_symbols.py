"""The delivered text names its symbols by the qualified identity their sources attest (#220).

The maintainer's decision of 15/12/2026: the text of the Code Memory that actually reaches the
LLM names the relevant symbols by their real qualified identities, so a reader can find the
declarations and the relation again without ambiguity -- `DatabaseClient.runshell_db`, never a
short `runshell_db` that several declarations of the same code answer to. The qualification may
not live only in the contract, and it may not be invented either: the file is added once, and only
when two observed files declare the same qualified name.

What the engine CAN and CANNOT do here is the whole shape of this file. The text is the proposer's
own `injection`, delivered verbatim (`stage.CodeMemory._card_line`): nothing in the engine
qualifies, rewrites or re-renders it, and #220 refuses a delivery-side rewrite, a contract change
and a storage change for this single piece of feedback. So the lever is the proposer's
instructions, and the surfaces pinned here are the two the decision is actually observable on:

- the prompt the proposer reads (`CodeMemory._proposal_prompt`), which must ASK for the qualified
  form of the prose, and which already CARRIES that form in its catalogue -- the qualified names
  were never missing, only the rule that says to write them;
- the text a call is given (`CodeMemory.selection`), which must carry what admission accepted
  untouched, homonyms included: two files declaring one qualified name are told apart by the file
  named once, never by the engine deduplicating or short-naming either of them.

These are deterministic transport and instruction checks, as #220 accepts: they cannot show that a
real model writes better text, and the A/B that would decide it belongs to #132.
"""
import json

from tests.test_code_memory_representation import claude_session, folded_digest
from tests.test_hook_queue import short_waits  # noqa: F401
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

# A ticket-shaped mechanism: one class, two declarations whose bare names collide with nothing in
# this file but whose qualified names are what an unambiguous card must write.
DATABASE = ('class DatabaseClient:\n'
            '\n'
            '    def runshell(self, command):\n'
            '        return self.db.execute(command)\n'
            '\n'
            '    def runshell_db(self, name):\n'
            '        return self.runshell("use " + name)\n')

# The same qualified name in two files: the case the file name exists for.
STORE = 'class Store:\n    def read(self):\n        return 1\n'


def stage_of(tmp_path, files, transcript=None):
    """A Code Memory stage that folded one Claude session reading every file of `files`: the
    digest the proposer reads and the stock admission writes to."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    root = tmp_path / "repo"
    root.mkdir()
    for name, content in files.items():
        (root / name).write_text(content)
    transcript = transcript or claude_session(tmp_path / "session.jsonl", root, tuple(files))
    stage = CodeMemory("repo")
    stage.workspace = root
    stage.update(transcript, iid="s0")
    return stage, root


# ---- the instruction: the prose must write the form the digest lists -------------------------

def test_the_prompt_asks_the_delivered_text_to_name_symbols_by_the_qualified_form(tmp_path):
    """The gap #220 closes: the prompt said `name the symbols involved` and then described the
    qualified form for `sources[].symbol` only, so what stopped a bare `runshell_db` from being
    delivered was nothing but the model's own taste. The instruction now covers the claim and the
    injection -- the two fields whose text is what the LLM reads -- and it ties the form to the
    digest's own catalogue rather than to the shape of a name."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    prompt = CodeMemory("repo")._proposal_prompt()
    assert "every symbol the claim or injection mentions" in prompt
    assert "the qualified form the digest lists for it" in prompt
    assert "its container chain, outermost first" in prompt
    assert "the bare name only for a declaration no container holds" in prompt
    assert "never a short name that several observed declarations answer to" in prompt


def test_the_prompt_names_the_file_only_for_a_cross_file_homonym(tmp_path):
    """The ticket's two bounds, kept together because only together do they make a rule: the file
    is named when two observed files declare the same qualified name -- the homonym -- and never
    otherwise, so a card does not become a list of paths; and no qualification is invented, so a
    card cannot name a declaration the digest never showed under a module name the engine does not
    derive."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    prompt = CodeMemory("repo")._proposal_prompt()
    assert "only when two observed files declare the same qualified name" in prompt
    assert "never a path per symbol" in prompt
    assert "coin no qualification the digest does not list" in prompt


def test_the_prompt_still_opens_with_the_sentence_the_harness_detects(tmp_path):
    """The rule is ADDED after the JSON shape, never woven into the opening: the benchmark's
    harness detects the proposer tick by the first sentence (`CODE_MEMORY_PROPOSER_MARKER`, one
    constant per native runner, and `experiments/tests/test_code_memory_four_arms.py` asserts it in
    the rendered prompt), so changing that sentence would silently disable the detection."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    prompt = CodeMemory("repo")._proposal_prompt()
    assert prompt.startswith("Mine repository-specific Code Memory")


def test_the_new_rule_does_not_displace_the_file_proof_refusals(tmp_path):
    """What admission still refuses must still be stated: the new sentence adds a rule about the
    prose, it does not replace the citation rules that precede it (`symbol-needed`,
    `symbol-unresolvable`, one declaration on every source)."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    prompt = CodeMemory("repo")._proposal_prompt()
    assert "name a declaration on every source" in prompt
    assert "symbol-needed" in prompt and "symbol-unresolvable" in prompt
    assert "stays admissible on a file proof" not in prompt


# ---- the material: the qualified form is what the prompt already carries ---------------------

def test_the_catalogue_lists_the_qualified_names_the_text_must_write(tmp_path):
    """Why the instruction is actionable with no engine change: the digest already lists
    `DatabaseClient.runshell` and `DatabaseClient.runshell_db` beside the file that declares them,
    so the proposer can write the qualified form without inventing or deriving anything. This is
    the ticket's own example, and it is the state before and after the wording."""
    files = {"client.py": DATABASE}
    stage, _root = stage_of(tmp_path, files)
    (entry,) = stage.digest.view()["excerpts"]
    assert entry["symbols"] == ["DatabaseClient", "DatabaseClient.runshell",
                                "DatabaseClient.runshell_db"]
    assert entry["path"] == "client.py"
    prompt = stage._proposal_prompt()
    for name in entry["symbols"]:
        assert name in prompt, f"the prompt does not list {name}"
    assert "client.py" in prompt


def test_two_files_declaring_one_qualified_name_are_told_apart_by_their_path(tmp_path):
    """The homonym the file name exists for: `Store.read` is one name in two observed files, so
    the qualified name alone names two declarations and the catalogue shows them under two paths.
    Nothing is merged and nothing is numbered: the proposer can see which file each one is in."""
    files = {"a.py": STORE, "b.py": STORE}
    stage, _root = stage_of(tmp_path, files)
    entries = stage.digest.view()["excerpts"]
    assert [(entry["path"], entry["symbols"]) for entry in entries] == [
        ("a.py", ["Store", "Store.read"]), ("b.py", ["Store", "Store.read"])]
    prompt = stage._proposal_prompt()
    assert "Store.read" in prompt and "a.py" in prompt and "b.py" in prompt


# ---- the transport: what admission accepted is what the call is given ------------------------

def test_the_card_is_the_admitted_text_verbatim_with_its_qualified_names(tmp_path):
    """The delivered line is the fact's own `injection`, untouched: the engine neither qualifies a
    short name on the way out nor shortens a qualified one, so what the proposer writes for
    `DatabaseClient.runshell_db` is what the LLM reads. A delivery-side rewrite is exactly what
    #220 refuses, and this is the test that would notice one arriving."""
    files = {"client.py": DATABASE}
    stage, _root = stage_of(tmp_path, files)
    injection = ("DatabaseClient.runshell_db runs its statements on the shell "
                 "DatabaseClient.runshell opens")
    candidate = {"id": "shell", "claim": "the db shell goes through the generic one",
                 "injection": injection,
                 "sources": [{"ref": "s0/0.0", "symbol": "DatabaseClient.runshell_db"}],
                 "detector": {"kind": "proof"}}
    assert stage._admit(candidate) == (True, "admitted")
    (fact,) = stage.facts.values()
    assert stage.contract_valid(fact)
    block, chosen = stage.selection(mentions=[("DatabaseClient.runshell_db", "client.py", 3,
                                               "symbol")])
    assert [(card, signal) for card, signal in chosen] == [(fact, "DatabaseClient.runshell_db")]
    assert "- " + json.dumps(injection, ensure_ascii=False) in block
    assert "DatabaseClient.runshell" in block and "DatabaseClient.runshell_db" in block


def test_a_cross_file_homonym_arrives_with_both_files_named_once(tmp_path):
    """The text the ticket asks for when qualified names collide: `a.py`'s `Store.read` and
    `b.py`'s `Store.read` reach the model in one card, each file named once, and nothing
    de-duplicates the repeated qualified name out of the sentence."""
    files = {"a.py": STORE, "b.py": STORE}
    stage, _root = stage_of(tmp_path, files)
    injection = "a.py's Store.read fills the cache that b.py's Store.read empties"
    candidate = {"id": "cache", "claim": "one store fills what the other empties",
                 "injection": injection,
                 "sources": [{"ref": "s0/0.0", "symbol": "Store.read"},
                             {"ref": "s0/0.1", "symbol": "Store.read"}],
                 "detector": {"kind": "proof"}}
    assert stage._admit(candidate) == (True, "admitted")
    (fact,) = stage.facts.values()
    block, chosen = stage.selection(mentions=[("Store.read", "a.py", 3, "symbol")])
    assert [(card, signal) for card, signal in chosen] == [(fact, "Store.read")]
    assert "- " + json.dumps(injection, ensure_ascii=False) in block
    assert block.count("Store.read") == 2 and "a.py" in block and "b.py" in block

# ---- the symbol homonym at delivery ----------------------------------------------------------
HOMONYMS = {"cache.py": STORE, "database.py": STORE}


def homonym_stage(tmp_path):
    """A stock of two cards, each proving `Store.read` in its own file: two files declare one
    qualified name, and each card is told apart only by the path its own proof carries."""
    stage, root = stage_of(tmp_path, HOMONYMS)
    for index, (iid, claim) in enumerate((("cache", "Cache read fills the store"),
                                          ("database", "Database read empties the store"))):
        assert stage._admit({"id": iid, "claim": claim,
                             "sources": [{"ref": f"s0/0.{index}", "symbol": "Store.read"}]}) \
            == (True, "admitted")
    return stage, root


def test_a_symbol_two_files_prove_selects_the_card_proving_it_in_the_named_file(tmp_path):
    """The defect this closes: `covering_symbol` compared the name alone, so a mention resolved
    to `cache.py` made the `database.py` card eligible too -- two different contracts, one name.
    The pair is what identifies a declaration, and it is read from one proof."""
    stage, _root = homonym_stage(tmp_path)
    cache, database = stage.facts.values()
    assert stage.symbolic(cache) == [("cache.py", "Store.read")]
    assert stage.symbolic(database) == [("database.py", "Store.read")]
    assert [fact.id for fact, _s in stage.named([("Store.read", "cache.py", 3, "symbol")])] \
        == [cache.id]
    assert [fact.id for fact, _s in stage.named([("Store.read", "database.py", 3, "symbol")])] \
        == [database.id]
    # A card that proves the symbol in a file it does not prove it in is not selected on it.
    assert stage.named([("Store.read", "elsewhere.py", 3, "symbol")]) == []


def test_the_path_and_the_symbol_are_compared_on_one_proof_never_on_two(tmp_path):
    """A multisymbol card proves `Store.read` in one file and `Store.open` in another. Its
    contract must not answer a mention of `Store.read` in the file that only proves
    `Store.open`: pairing the two fields across two proofs would invent a declaration."""
    stage, _root = stage_of(tmp_path, {"a.py": STORE,
                                       "b.py": "class Store:\n    def open(self):\n"
                                               "        return 2\n"})
    assert stage._admit({"id": "pair", "claim": "the read opens what the other reads",
                         "sources": [{"ref": "s0/0.0", "symbol": "Store.read"},
                                     {"ref": "s0/0.1", "symbol": "Store.open"}]}) \
        == (True, "admitted")
    (fact,) = stage.facts.values()
    assert stage.symbolic(fact) == [("a.py", "Store.read"), ("b.py", "Store.open")]
    # Each mention answers on the proof that carries both its fields ...
    assert [f.id for f, _s in stage.named([("Store.read", "a.py", 3, "symbol")])] == [fact.id]
    assert [f.id for f, _s in stage.named([("Store.open", "b.py", 3, "symbol")])] == [fact.id]
    # ... and neither answers where only half of the pair is proved.
    assert stage.named([("Store.read", "b.py", 3, "symbol")]) == []
    assert stage.named([("Store.open", "a.py", 3, "symbol")]) == []


def _seam(command, root, signals, cwd=None, vetoes=None):
    """The call's mentions, through the seam both callers share."""
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    p = {"hook_event_name": "PostToolUse", "tool_response": {"content": "ok"},
         "tool_name": "bash", "tool_input": {"command": command}}
    return named_files(Host(), p, signals, cwd=str(cwd or root), root=str(root),
                       vetoes=vetoes)


def _claims(stage, mentions):
    """The claim of each card a mention list selects: the identity a reader of the text sees."""
    return [fact.spec["claim"] for fact, _signal in stage.named(mentions)]


def test_a_symbol_homonym_without_a_written_path_names_nothing(tmp_path):
    """The upstream half: a name in the text is not a declaration. Two files prove
    `Store.read`, so `grep -n Store.read` names neither -- and a path the call actually wrote,
    resolved to one of them, is what says which was meant. Nothing here reads a symbol index."""
    stage, root = homonym_stage(tmp_path)
    signals = stage.nameable()
    assert _seam("grep -n Store.read", root, signals) == []
    assert [(m[0], m[1]) for m in _seam("grep -n Store.read cache.py", root, signals)] == [
        ("Store.read", "cache.py"), ("cache.py", "cache.py")]
    assert _claims(stage, _seam("grep -n Store.read cache.py", root, signals)) == [
        "Cache read fills the store"]
    # The same call names database.py by its path: that one answers, and a path never donates
    # its basename to the other file.
    assert _claims(stage, _seam("grep -n Store.read database.py", root, signals)) == [
        "Database read empties the store"]


def test_two_independent_mentions_in_one_call_resolve_apart(tmp_path):
    """One call, two mentions: the ambiguous bare name is dropped and the resolved write stands.
    A refusal is this mention's alone, never the call's."""
    stage, root = homonym_stage(tmp_path)
    assert [(m[0], m[1], m[3]) for m in _seam("cat cache.py; grep -n Store.read", root,
                                              stage.nameable())] == [
        ("Store.read", "cache.py", "symbol"), ("cache.py", "cache.py", "file")]


def test_a_symbol_no_other_file_proves_is_still_a_mention_on_its_own(tmp_path):
    """The other side of the same rule: ambiguity is what vetoes, not symbolhood. One file
    declaring `Store.read` is named by the bare name as it always was."""
    stage, root = stage_of(tmp_path, {"only.py": STORE})
    assert stage._admit({"id": "only", "claim": "The only read",
                         "sources": [{"ref": "s0/0.0", "symbol": "Store.read"}]}) \
        == (True, "admitted")
    assert [(m[0], m[1]) for m in _seam("grep -n Store.read", root, stage.nameable())] == [
        ("Store.read", "only.py")]


def test_an_uncarded_homonym_is_a_limit_and_not_a_guessed_answer(tmp_path):
    """The mechanism has no symbol index and #220 adds none: an ambiguity it cannot see is not
    one it arbitrates. A file that declares `Store.read` with no entry in this stock is invisible
    here, so the covered declaration is still named -- the documented limit, pinned so that a
    later change to it is a decision and not a drift. Nothing is traced for it (#223): a case the
    veto does not detect is not one it may report as detected."""
    stage, root = stage_of(tmp_path, HOMONYMS)
    assert stage._admit({"id": "cache", "claim": "Cache read fills the store",
                         "sources": [{"ref": "s0/0.0", "symbol": "Store.read"}]}) \
        == (True, "admitted")
    vetoes = []
    assert [(m[0], m[1]) for m in _seam("grep -n Store.read", root, stage.nameable(),
                                        vetoes=vetoes)] == [("Store.read", "cache.py")]
    assert vetoes == []


# ---- the veto's own trace (#223) -------------------------------------------------------------

def test_a_vetoed_symbol_mention_is_traced_with_its_candidates(tmp_path):
    """The one thing the veto could not say before #223 -- that it fired. `grep -n Store.read`
    names neither file, so nothing is delivered for it and one record carries the qualified
    name, the candidate files the stock knows, and the reason. One occurrence is one record:
    the trace does not wait for a repetition, and it decides nothing."""
    stage, root = homonym_stage(tmp_path)
    vetoes = []
    assert _seam("grep -n Store.read", root, stage.nameable(), vetoes=vetoes) == []
    assert vetoes == [{"name": "Store.read", "candidates": ["cache.py", "database.py"],
                       "reason": "symbol-ambiguous"}]


def test_a_call_that_names_its_file_leaves_no_ambiguity_trace(tmp_path):
    """The other side of the trace: a call that wrote the file said which declaration it meant,
    so no veto fired and there is nothing to count. The card is the one it always was."""
    stage, root = homonym_stage(tmp_path)
    vetoes = []
    assert _claims(stage, _seam("grep -n Store.read cache.py", root, stage.nameable(),
                               vetoes=vetoes)) == ["Cache read fills the store"]
    assert vetoes == []


def test_a_single_candidate_symbol_mention_traces_nothing(tmp_path):
    """#223 refuses a systematic log: one file declaring `Store.read` leaves the mention
    unambiguous, so a bare name still names it and no record is written."""
    stage, root = stage_of(tmp_path, {"only.py": STORE})
    assert stage._admit({"id": "only", "claim": "The only read",
                         "sources": [{"ref": "s0/0.0", "symbol": "Store.read"}]}) \
        == (True, "admitted")
    vetoes = []
    assert [(m[0], m[1]) for m in _seam("grep -n Store.read", root, stage.nameable(),
                                        vetoes=vetoes)] == [("Store.read", "only.py")]
    assert vetoes == []


def _learned_homonym_stock(tmp_path, env, repo, monkeypatch):
    """The state the trace needs, learned through the plugin's own five sessions: two cards, each
    proving `Store.read` in its own file, so a bare mention of the name is ambiguous."""
    import pytest
    pytest.importorskip("tree_sitter_language_pack")
    from pathlib import Path
    from tests.test_code_memory_workflow import learn_code_memory
    for rel, code in HOMONYMS.items():
        (Path(repo) / rel).write_text(code)
    return learn_code_memory(
        tmp_path, env, repo, monkeypatch, HOMONYMS,
        [{"id": "cache", "claim": "Cache read fills the store", "source": "cache.py",
          "symbol": "Store.read"},
         {"id": "database", "claim": "Database read empties the store", "source": "database.py",
          "symbol": "Store.read"}])


def test_the_veto_is_traced_in_the_events_log_where_the_plugin_already_writes(
        tmp_path, env, repo, monkeypatch):
    """End to end through the plugin's own hook: the bare mention delivers nothing and leaves
    one `code_memory_veto` entry in the log the plugin already writes -- the qualified name, both
    candidate files and the reason -- so real usage can be counted without a counter, an index
    or a second walk. The call that named its file delivers its card and adds no such entry."""
    from tests.test_live_hooks import call, store_for  # noqa: F401
    enabled = _learned_homonym_stock(tmp_path, env, repo, monkeypatch)

    def post(command, sid):
        call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                       "session_id": sid, "cwd": repo})
        return json.dumps(call(enabled, {
            "hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Bash", "tool_input": {"command": command},
            "tool_response": {"content": "ok"}}))

    assert "Cache read fills the store" not in post("grep -n Store.read", "bare")
    vetoes = [e for e in store_for(enabled, repo).read_lines("events.jsonl")
              if e["kind"] == "code_memory_veto"]
    assert [(e["name"], e["candidates"], e["reason"]) for e in vetoes] == [
        ("Store.read", ["cache.py", "database.py"], "symbol-ambiguous")]
    assert "Cache read fills the store" in post("grep -n Store.read cache.py", "cache")
    assert [e for e in store_for(enabled, repo).read_lines("events.jsonl")
            if e["kind"] == "code_memory_veto"] == vetoes


def test_a_queued_bare_mention_is_traced_once_when_the_queue_applies_it(
        tmp_path, env, repo, monkeypatch, short_waits):
    """A hook that loses the session lock answers `{}` and leaves its event queued -- on Claude
    Code that is the ordinary shape of parallel tool calls -- and whoever holds the lock applies
    it afterwards. Both hooks run the mention search for that one event, so a trace written where
    a mention is DETECTED would be written twice and the count the trace exists for reads double.
    The hook that settles nothing writes nothing; the one that applies the event writes the line.
    The queue is asserted, not just the count: the same bare mention with the lock free is what
    the test above pins, and it never goes near the queue."""
    from tests.test_hook_queue import base, behind_the_lock, events, waiting
    from tests.test_live_hooks import _post
    enabled = _learned_homonym_stock(tmp_path, env, repo, monkeypatch)
    call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                   "session_id": "s", "cwd": repo})
    bare = _post(base(repo), "Bash", {"command": "grep -n Store.read"}, "ok")
    assert behind_the_lock(enabled, bare) == {}
    assert waiting(enabled) == 1        # the hook lost the lock and left its event queued
    assert events(enabled, repo, "code_memory_veto") == []
    call(enabled, dict(base(repo), hook_event_name="Stop", stop_hook_active=False))
    assert waiting(enabled) == 0        # the hook that held the lock applied it, once
    vetoes = events(enabled, repo, "code_memory_veto")
    assert [(e["name"], e["candidates"], e["reason"]) for e in vetoes] == [
        ("Store.read", ["cache.py", "database.py"], "symbol-ambiguous")]


def test_a_subagents_call_traces_nothing_while_the_same_call_from_the_parent_does(
        tmp_path, env, repo, monkeypatch):
    """The trace is written where a mention is SETTLED for delivery, so an event that settles
    none writes none. A subagent's tool call is stopped by the live controller before the
    connector that settles mentions, and is never given a card, so there is no refusal to record:
    counting it would count vetoes of cards that were never going to be delivered. The same call
    from the session itself traces its line, which is what makes this a scope and not a gap --
    the subagent's answer reaches the parent's context, but that is the parent's event, not this
    one. Stated in ADR 0004 rather than traded silently."""
    from tests.test_live_hooks import _post
    enabled = _learned_homonym_stock(tmp_path, env, repo, monkeypatch)
    call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                   "session_id": "sub", "cwd": repo})
    bare = {"command": "grep -n Store.read"}
    session = {"session_id": "sub", "transcript_path": "", "cwd": repo}
    call(enabled, dict(_post(session, "Bash", bare, "ok"), agent_id="child"))
    vetoes = [e for e in store_for(enabled, repo).read_lines("events.jsonl")
              if e["kind"] == "code_memory_veto"]
    assert vetoes == []
    call(enabled, _post(session, "Bash", bare, "ok"))
    assert [(e["name"], e["reason"]) for e in
            store_for(enabled, repo).read_lines("events.jsonl")
            if e["kind"] == "code_memory_veto"] == [("Store.read", "symbol-ambiguous")]


def test_a_fold_between_the_detection_and_the_selection_traces_the_veto_once(
        tmp_path, env, repo, monkeypatch):
    """A search is not an occurrence. The event's mentions are searched again when a fold
    committed between the detection and the selection (#6), and the same veto fires again on the
    same call -- so the record is kept once per occurrence, or the count the trace exists for
    reads twice what the calls say. The card the call did name still arrives, and the fold's own
    card is selected on as it always was."""
    from tests.test_code_memory_controller import cover
    from tests.test_live_hooks import call, store_for  # noqa: F401
    enabled = _learned_homonym_stock(tmp_path, env, repo, monkeypatch)
    cover(enabled, repo, "notes.txt", "card for notes.txt")
    import tokeneconomizer.code_memory.mentions as mentions_mod
    real, calls = mentions_mod.named_files, []

    def folding(host, p, signals=(), cwd="", root="", vetoes=None):
        # The fold also changes which files declare the same symbol.
        if calls:
            signals = [*signals, ("Store.read", "third.py", "symbol")]
        found = real(host, p, signals, cwd=cwd, root=root, vetoes=vetoes)
        if not calls:
            cover(enabled, repo, "extra.txt", "card the fold added")
        calls.append(p)
        return found

    monkeypatch.setattr(mentions_mod, "named_files", folding)
    call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                   "session_id": "folded", "cwd": repo})
    out = json.dumps(call(enabled, {
        "hook_event_name": "PostToolUse", "session_id": "folded", "cwd": repo,
        "tool_name": "Bash", "tool_input": {"command": "cat notes.txt; grep -n Store.read"},
        "tool_response": {"content": "ok"}}))
    assert "card for notes.txt" in out
    assert len(calls) == 2      # the event's detection, then the one under the lock
    vetoes = [e for e in store_for(enabled, repo).read_lines("events.jsonl")
              if e["kind"] == "code_memory_veto"]
    assert [(e["name"], e["candidates"], e["reason"]) for e in vetoes] == [
        ("Store.read", ["cache.py", "database.py", "third.py"], "symbol-ambiguous")]


def test_a_trace_that_cannot_be_written_costs_no_card_and_is_recorded(
        tmp_path, env, repo, monkeypatch):
    """The trace is worth less than the card, so its write fails open: the hook answers, the card
    the call did name is delivered, and the veto drops exactly what it always dropped. It does not
    fail in SILENCE either -- a step that fails open without failing the hook leaves a traceback
    in `errors.log`, written straight to the file so a broken store cannot starve it (the seam the
    plugin hands every Code Memory step)."""
    from pathlib import Path
    from tokeneconomizer.plugin.paths import state_root
    from tokeneconomizer.plugin.store import Store
    from tests.test_code_memory_controller import cover
    from tests.test_live_hooks import call, store_for  # noqa: F401
    enabled = _learned_homonym_stock(tmp_path, env, repo, monkeypatch)
    cover(enabled, repo, "notes.txt", "card for notes.txt")
    real = Store.append

    def failing(self, name, record):
        if record.get("kind") == "code_memory_veto":
            raise OSError("the events log is not writable")
        return real(self, name, record)

    monkeypatch.setattr(Store, "append", failing)
    call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                   "session_id": "broken", "cwd": repo})
    out = json.dumps(call(enabled, {
        "hook_event_name": "PostToolUse", "session_id": "broken", "cwd": repo,
        "tool_name": "Bash", "tool_input": {"command": "cat notes.txt; grep -n Store.read"},
        "tool_response": {"content": "ok"}}))
    assert "card for notes.txt" in out
    assert not [e for e in store_for(enabled, repo).read_lines("events.jsonl")
                if e["kind"] == "code_memory_veto"]
    log = (Path(state_root(enabled)) / "errors.log").read_text(encoding="utf-8")
    assert "OSError: the events log is not writable" in log


def test_only_the_card_of_the_file_the_call_resolved_is_delivered(
        tmp_path, env, repo, monkeypatch):
    """The chain, end to end: two cards prove the same qualified name in two files, a bare
    mention delivers neither, and a mention the call resolved to one file delivers that one card
    -- not its homonym's."""
    import pytest
    pytest.importorskip("tree_sitter_language_pack")
    from tests.test_code_memory_workflow import learn_code_memory
    from tests.test_live_hooks import call, store_for  # noqa: F401
    from pathlib import Path
    files = {"cache.py": STORE, "database.py": STORE}
    for rel, code in files.items():
        (Path(repo) / rel).write_text(code)
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch, files,
        [{"id": "cache", "claim": "Cache read fills the store", "source": "cache.py",
          "symbol": "Store.read"},
         {"id": "database", "claim": "Database read empties the store", "source": "database.py",
          "symbol": "Store.read"}])

    def post(command, sid):
        call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                       "session_id": sid, "cwd": repo})
        return json.dumps(call(enabled, {
            "hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Bash", "tool_input": {"command": command},
            "tool_response": {"content": "ok"}}))

    bare = post("grep -n Store.read", "bare")
    assert "Cache read fills the store" not in bare
    assert "Database read empties the store" not in bare
    cache = post("grep -n Store.read cache.py", "cache")
    assert "Cache read fills the store" in cache
    assert "Database read empties the store" not in cache
    database = post("grep -n Store.read database.py", "database")
    assert "Database read empties the store" in database
    assert "Cache read fills the store" not in database
