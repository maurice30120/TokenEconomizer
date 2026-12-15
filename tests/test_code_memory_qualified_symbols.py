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
