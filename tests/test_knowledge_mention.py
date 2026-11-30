"""A tool call names a file or a symbol, and only what it names becomes eligible.

The `parser.py` example of the ticket: an entry about `parse_token`, one about `write_token`
and one about the file itself. Naming the file -- by its path or its bare name -- makes all
three eligible; naming only `parse_token` makes the first one eligible and nothing else, so
the path a symbol was inferred in never counts as a file mention.
"""
import json
from pathlib import Path

import pytest

from tests.test_knowledge_workflow import learn_knowledge
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

pytest.importorskip("tree_sitter_language_pack")

PARSER = "src/parser.py"
CODE = "def parse_token(text):\n    return text\n\n\ndef write_token(text):\n    return text\n"
PARSE, WRITE, FILE = ("parse_token reads one", "write_token writes one",
                      "parser.py holds the token helpers")
# host, the tool that reads a file, where its path goes, the shell tool
HOSTS = [("pi", "read", "path", "bash"), ("copilot", "view", "path", "bash"),
         ("claude", "Read", "file_path", "Bash")]


@pytest.fixture
def cards(tmp_path, env, repo, monkeypatch):
    from tokeneconomizer.knowledge.stage import Knowledge, workspace_id
    from tokeneconomizer.plugin.context import LiveContext
    from tokeneconomizer.plugin.hosts import ClaudeCode, Copilot, Pi
    enabled = learn_knowledge(
        tmp_path, env, repo, monkeypatch, {PARSER: CODE},
        [{"id": "parse", "claim": PARSE, "source": PARSER, "symbol": "parse_token"},
         {"id": "write", "claim": WRITE, "source": PARSER, "symbol": "write_token"},
         {"id": "file", "claim": FILE, "source": PARSER}])
    source = LiveContext.build(ClaudeCode(), repo, enabled)
    stage = Knowledge.load(workspace_id(source.repo.label, repo), source.mech_dir)
    for host in (Pi(), Copilot()):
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
             if e["kind"] == "knowledge"]
    assert [(e["signal"], e["trigger"], e["read_before"]) for e in entry] == [
        ("parse_token", "tool", False)]
    # Opening the file afterwards gives the rest, and the entry already received once more.
    later = _call(cards, repo, host, read_tool, read_key, str(Path(repo) / PARSER),
                  f"{host}-symbol")
    assert WRITE in later and FILE in later and PARSE not in later
