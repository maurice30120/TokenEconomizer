"""A tool call names a file or a symbol, and only what it names becomes eligible.

The `parser.py` example of the ticket: an entry about `parse_token`, one about `write_token`
and one about the module's third declaration. Naming the file -- by its path, or by its bare
name when the workspace holds one file by that name (`test_code_memory_mention_ambiguity.py`
pins the ambiguous case) -- makes all three eligible; naming only `parse_token` makes the first
one eligible and nothing else, so the path a symbol was inferred in never counts as a file
mention.

There is no file contract to name any more (#192): every entry stands on a declaration, and a
file's own name reaches an entry through its path, never through a whole-file proof. The one
place a file contract still appears is `dotless_cards`, which plants one by hand because a
STORED entry admitted before the switch keeps verifying (`proof.verify_proof`'s file branch).
"""
import json
from pathlib import Path

import pytest

from tests.test_code_memory_workflow import learn_code_memory
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

pytest.importorskip("tree_sitter_language_pack")

PARSER = "src/parser.py"
CODE = ("def parse_token(text):\n    return text\n\n\n"
        "def write_token(text):\n    return text\n\n\n"
        "def tokens():\n    \"\"\"The token helpers parser.py holds.\"\"\"\n    return ()\n")
PARSE, WRITE, FILE = ("parse_token reads one", "write_token writes one",
                      "tokens names the token helpers parser.py holds")
# Another covered file, which no call in these tests names: the entry that must stay out.
LEXER = "src/lexer.py"
LEX = "lex_line lexes one"
# host, the tool that reads a file, where its path goes, the shell tool
HOSTS = [("pi", "read", "path", "bash"), ("copilot", "view", "path", "bash"),
         ("claude", "Read", "file_path", "Bash"),
         ("vibe", "file_system.read_file", "file_path", "file_system.bash")]


@pytest.fixture
def cards(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Copilot, Pi, Vibe
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch,
        {PARSER: CODE, LEXER: "def lex_line(text):\n    return text\n"},
        [{"id": "parse", "claim": PARSE, "source": PARSER, "symbol": "parse_token"},
         {"id": "write", "claim": WRITE, "source": PARSER, "symbol": "write_token"},
         {"id": "file", "claim": FILE, "source": PARSER, "symbol": "tokens"},
         {"id": "lex", "claim": LEX, "source": LEXER, "symbol": "lex_line"}])
    source = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(source.repo.key, source.mech_dir)
    for host in (Pi(), Copilot(), Vibe()):
        stage.save(LiveContext.build(host, repo, enabled).mech_dir)
    return enabled


def _call(settings, repo, host, tool, key, value, sid):
    return json.dumps(call(settings, {
        "hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
        "tool_name": tool, "tool_input": {key: value},
        "tool_response": {"content": "ok"}}, host if host != "claude" else None))


@pytest.mark.parametrize("host,read_tool,read_key,shell", HOSTS)
def test_a_call_that_names_the_path_or_the_bare_name_makes_every_entry_on_the_file_eligible(
        cards, repo, host, read_tool, read_key, shell):
    path = _call(cards, repo, host, read_tool, read_key, str(Path(repo) / PARSER),
                 f"{host}-path")
    assert PARSE in path and WRITE in path and FILE in path
    bare = _call(cards, repo, host, shell, "command", "cat parser.py", f"{host}-bare")
    assert PARSE in bare and WRITE in bare and FILE in bare


@pytest.mark.parametrize("host,read_tool,read_key,shell", HOSTS)
def test_a_call_that_names_only_a_symbol_makes_only_the_entries_on_that_symbol_eligible(
        cards, repo, host, read_tool, read_key, shell):
    """The two symbols of one file, only one named: the other symbol's entry and the file's own
    entry stay out, so the path inferred from the symbol is never a file mention."""
    symbol = _call(cards, repo, host, shell, "command", "grep -rn parse_token src",
                   f"{host}-symbol")
    assert PARSE in symbol
    assert WRITE not in symbol and FILE not in symbol
    entry = [e for e in store_for(cards, repo, host).read_lines("events.jsonl")
             if e["kind"] == "code_memory"]
    assert [(e["signal"], e["trigger"], e["read_before"]) for e in entry] == [
        ("parse_token", "tool", False)]
    # Opening the file afterwards gives the rest, and the entry already received once more.
    later = _call(cards, repo, host, read_tool, read_key, str(Path(repo) / PARSER),
                  f"{host}-symbol")
    assert WRITE in later and FILE in later and PARSE not in later


@pytest.mark.parametrize("host,shell", [(host, shell) for host, _read, _key, shell in HOSTS])
def test_a_call_that_names_two_symbols_of_one_file_makes_both_entries_eligible(
        cards, repo, host, shell):
    """Both symbols of the file named in one call: each entry becomes eligible, together, and
    neither the file's own entry nor another file's stays in."""
    both = _call(cards, repo, host, shell, "command",
                 "grep -rn -e parse_token -e write_token src", f"{host}-two-symbols")
    assert PARSE in both and WRITE in both
    assert FILE not in both and LEX not in both
    entry = [e for e in store_for(cards, repo, host).read_lines("events.jsonl")
             if e["kind"] == "code_memory"]
    assert sorted(e["signal"] for e in entry) == ["parse_token", "write_token"]


MAKEFILE = "Makefile"
RELEASE = "make release publishes the package"
FILE_MAKE = "the Makefile holds the build"


@pytest.fixture
def dotless_cards(repo, env, monkeypatch):
    """A stage whose two entries cover the extensionless `Makefile`: one about a symbol
    declared in it, one about the file itself.

    No grammar covers an extensionless file, so `symbol_proof` can build no contract for one:
    the contract is admitted by hand here, because this fixture is about which entries a mention
    of the dotless file makes eligible, never about what proves them.
    """
    from tokeneconomizer.code_memory.proof import file_proof
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode
    monkeypatch.setattr("tokeneconomizer.code_memory.distiller.verify_proof",
                        lambda root, proof: True)
    enabled = dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                   TE_TOOLPRUNE="off")
    (Path(repo) / MAKEFILE).write_text("release:\n\tpython -m build\n")
    ctx = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    proofs = {"release": {"kind": "symbol", "path": MAKEFILE, "symbol": "release"},
              "file": file_proof(repo, MAKEFILE, (Path(repo) / MAKEFILE).read_bytes(),
                                 complete=True)}
    for fact_id, claim in (("release", RELEASE), ("file", FILE_MAKE)):
        stage.facts[fact_id] = CodeMemory.FACT_CLS(
            {"id": fact_id, "claim": claim, "injection": claim, "detector": {},
             "proof": [proofs[fact_id]], "provenance": {"sources": []}})
    stage.save(ctx.mech_dir)
    return enabled


def test_a_bare_name_of_a_dotless_file_makes_its_symbols_entry_eligible(dotless_cards, repo):
    """`Makefile` has no dot, and no shape of its name says file rather than symbol: the kind
    the contract carries does. A call naming it gets the entry about a symbol declared in it,
    while a call naming only that symbol still gets only the symbol's entry."""
    file_named = json.dumps(_call(dotless_cards, repo, "claude", "bash", "command",
                                  "cat Makefile", "dotless-file"))
    assert RELEASE in file_named and FILE_MAKE in file_named
    symbol = json.dumps(_call(dotless_cards, repo, "claude", "bash", "command",
                              "grep -rn release src", "dotless-symbol"))
    assert RELEASE in symbol and FILE_MAKE not in symbol


STORE = "src/store.py"
STORE_CODE = ("class Store:\n"
              "    def read(self, key):\n        return key\n"
              "\n\ndef parse_token(text):\n    return text\n")
READ = "Store.read returns the key"
TOKEN = "parse_token reads one"


@pytest.fixture
def method_cards(tmp_path, env, repo, monkeypatch):
    """Two entries on one file: one about a method, one about a module function, learned through
    Claude Code and given to the hosts these tests call."""
    from tokeneconomizer.code_memory.stage import CodeMemory
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Copilot, Pi, Vibe
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch, {STORE: STORE_CODE},
        [{"id": "read", "claim": READ, "source": STORE, "symbol": "Store.read"},
         {"id": "token", "claim": TOKEN, "source": STORE, "symbol": "parse_token"}])
    source = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = CodeMemory.load(source.repo.key, source.mech_dir)
    for host in (Pi(), Copilot(), Vibe()):
        stage.save(LiveContext.build(host, repo, enabled).mech_dir)
    return enabled


@pytest.mark.parametrize("host,shell", [(host, shell) for host, _read, _key, shell in HOSTS])
def test_a_method_card_arrives_on_its_qualified_identifier_only(method_cards, repo, host, shell):
    """A declaration is named as its code names it: a call writing `Store.read` gets its card,
    while a call writing only `read`, `Store` or a command rewritten as `rtk read` names no
    declaration and gets nothing -- on every host. Naming the file itself still names it."""
    named = json.dumps(_call(method_cards, repo, host, shell, "command",
                             "grep -rn Store.read src", f"{host}-qualified"))
    assert READ in named and TOKEN not in named
    for text in ("grep -rn read src", "grep -rn Store src", "rtk read"):
        out = json.dumps(_call(method_cards, repo, host, shell, "command", text,
                               f"{host}-{text}"))
        assert READ not in out and TOKEN not in out, text
    by_file = json.dumps(_call(method_cards, repo, host, shell, "command", "cat store.py",
                               f"{host}-file"))
    assert READ in by_file and TOKEN in by_file
    by_path = json.dumps(_call(method_cards, repo, host, shell, "command", f"cat {STORE}",
                              f"{host}-path"))
    assert READ in by_path and TOKEN in by_path


@pytest.mark.parametrize("host,shell", [(host, shell) for host, _read, _key, shell in HOSTS])
@pytest.mark.parametrize("text", ["grep -rn Outer.Store.read src",
                                  "grep -rn Store.read.more src"])
def test_a_call_that_names_a_longer_dot_chain_names_no_shorter_symbol(
        method_cards, repo, host, shell, text):
    """A dot between identifiers joins them into one symbol name, so a call naming a longer
    chain names another symbol: `Outer.Store.read` and `Store.read.more` are not `Store.read`,
    and neither entry of the file arrives."""
    out = json.dumps(_call(method_cards, repo, host, shell, "command", text,
                           f"{host}-chain-{text}"))
    assert READ not in out and TOKEN not in out


@pytest.mark.parametrize("host,shell", [(host, shell) for host, _read, _key, shell in HOSTS])
def test_a_bare_symbol_is_not_named_as_the_leaf_of_a_dot_chain(
        method_cards, repo, host, shell):
    """`obj.parse_token` names a different symbol from the bare `parse_token`."""
    out = json.dumps(_call(method_cards, repo, host, shell, "command",
                           "grep -rn obj.parse_token src", f"{host}-leaf"))
    assert TOKEN not in out and READ not in out


@pytest.mark.parametrize("text, signal, named", [
    ("Outer.Store.read", "Store.read", False),
    ("Store.read.more", "Store.read", False),
    ("xStore.read", "Store.read", False),
    ("obj.parse_token", "parse_token", False),
    ("results[0].parse_token", "parse_token", True),
    ("factory().Store.read", "Store.read", True),
    (".Store.read", "Store.read", True),
    ("...Store.read", "Store.read", True),
    ("Store.read", "Store.read", True),
    ("--flag=Store.read", "Store.read", True),
    ("Store.read.", "Store.read", True),
    ('"Store.read"', "Store.read", True),
    ("Store.read()", "Store.read", True)])
def test_a_symbol_is_named_only_by_its_whole_dotted_name(text, signal, named):
    """Only dots between identifier characters extend the name on either side."""
    from tokeneconomizer.code_memory.stage import SYMBOL, match_strength
    assert match_strength(text, signal, "symbol") == (SYMBOL if named else 0)


def test_a_path_with_no_file_name_names_no_file():
    """A derived bare name of `""` would match every text; it names nothing instead."""
    from tokeneconomizer.code_memory.stage import FILE_NAME, match_strength
    assert match_strength("anything at all here", "src/", "file") == 0
    assert match_strength("anything at all here", "src/", "file") != FILE_NAME


@pytest.mark.parametrize("host,shell", [(host, shell) for host, _read, _key, shell in HOSTS])
@pytest.mark.parametrize("text", ["grep -rn Store.read src", "grep -rn Store.read. src",
                                  'grep -rn "Store.read" src',
                                  "grep -rn Store.read() src",
                                  "grep -F '...Store.read' src"])
def test_punctuation_delimits_the_symbol(
        method_cards, repo, host, shell, text):
    """Punctuation on either side leaves the entire symbol visible to the hook."""
    out = json.dumps(_call(method_cards, repo, host, shell, "command", text,
                           f"{host}-delimited-{text}"))
    assert READ in out and TOKEN not in out
