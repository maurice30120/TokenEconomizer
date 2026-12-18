"""The Code Memory line a session start shows: how much this repository holds, once, and never
as context.

An entry reaches the model after a tool call that names the file or symbol it covers (#236), so a
session start is the one moment the plugin can say what the memory holds without paying for it in
context: the notice names the active count and the command that lists the entries, and injects
none of them. It says nothing when the stock is empty or Code Memory is off, and once only, so
every session of a repository does not repeat it.
"""
import json
from pathlib import Path

import pytest

from tests.test_code_memory_controller import cover
from tests.test_code_memory_state import stock_file
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401


@pytest.fixture
def code_memory(env):
    """Code Memory on, and nothing else: the session start's other notices have their own
    tests."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def start(enabled, repo, sid, tmp_path, host=None):
    """A session starting in this repository, as the hook answers it."""
    transcript = tmp_path / f"{sid}.jsonl"
    transcript.write_text("")
    return call(enabled, {"hook_event_name": "SessionStart", "session_id": sid,
                          "source": "startup", "transcript_path": str(transcript),
                          "cwd": repo}, host)


def test_the_start_says_what_code_memory_holds_and_injects_none_of_it(
        code_memory, repo, tmp_path):  # noqa: F811
    """The count, the label and the command that lists the entries, in a notice: the card itself
    is not given to the model here, and there is no context to carry it."""
    cover(code_memory, repo, "source.py", "Source holds alpha")
    res = start(code_memory, repo, "n1", tmp_path)
    assert res["systemMessage"] == (
        "TokenEconomizer: 1 Code Memory entry is held for acme/widget; it is given after a "
        "tool call that names the file or symbol it covers, so this session's context starts "
        "with none (review with `te --host claude code-memory`).")
    assert "hookSpecificOutput" not in res          # said, not injected
    assert "Source holds alpha" not in json.dumps(res)


def test_the_notice_reads_right_for_several_entries(code_memory, repo, tmp_path):  # noqa: F811
    """Two entries are two, in the plural: the count is the stock's, not a fixed word."""
    cover(code_memory, repo, "source.py", "Source holds alpha")
    cover(code_memory, repo, "other.py", "Other holds beta")
    assert start(code_memory, repo, "n1", tmp_path)["systemMessage"] == (
        "TokenEconomizer: 2 Code Memory entries are held for acme/widget; each is given after "
        "a tool call that names the file or symbol it covers, so this session's context starts "
        "with none (review with `te --host claude code-memory`).")


def test_the_start_says_it_once(code_memory, repo, tmp_path):  # noqa: F811
    """The next session of the same repository already knows: the line is not repeated, and a
    stock that grew says the new count instead. The notice digest store is what remembers: the
    line's digest is recorded under `code_memory` when the line is said, and a new count is a
    new digest."""
    cover(code_memory, repo, "source.py", "Source holds alpha")
    assert "1 Code Memory entry is held" in start(code_memory, repo, "n1", tmp_path)["systemMessage"]
    store = store_for(code_memory, repo)
    seen = store.read("notices.json") or {}
    assert "code_memory" in seen                    # the digest of the said line, recorded
    assert "systemMessage" not in start(code_memory, repo, "n2", tmp_path)
    cover(code_memory, repo, "other.py", "Other holds beta")
    assert "2 Code Memory entries are held" in start(code_memory, repo, "n3", tmp_path)["systemMessage"]
    assert store.read("notices.json")["code_memory"] != seen["code_memory"]   # a new count


def test_a_session_start_says_nothing_when_the_stock_is_empty(
        code_memory, repo, tmp_path):  # noqa: F811
    """Nothing learned here: there is nothing to review, so nothing is said."""
    assert "systemMessage" not in start(code_memory, repo, "n1", tmp_path)


def test_a_stock_learned_earlier_is_not_announced_with_code_memory_off(
        code_memory, repo, tmp_path):  # noqa: F811
    """Code Memory off is an install without Code Memory: an entry it learned before is still on
    disk, and the session that turns the mechanism off is not told about it."""
    cover(code_memory, repo, "source.py", "Source holds alpha")
    off = dict(code_memory, TE_CODE_MEMORY="off")
    assert "systemMessage" not in start(off, repo, "n1", tmp_path)


def test_a_stock_learned_earlier_is_not_announced_in_shadow(
        code_memory, repo, tmp_path):  # noqa: F811
    """Shadow says nothing and marks nothing as seen -- no line, and no digest in the notice
    store either: the next ordinary session still announces the stock."""
    cover(code_memory, repo, "source.py", "Source holds alpha")
    shadow = dict(code_memory, TE_SHADOW="1")
    assert "systemMessage" not in start(shadow, repo, "shadow", tmp_path)
    store = store_for(code_memory, repo)
    assert "code_memory" not in (store.read("notices.json") or {})   # no digest recorded
    notice = start(code_memory, repo, "ordinary", tmp_path)["systemMessage"]
    assert "1 Code Memory entry is held" in notice


def test_a_malformed_stock_does_not_cost_the_other_start_outputs(
        code_memory, repo, tmp_path):  # noqa: F811
    """A bad stock costs only its own notice: the hook still returns the cached Micro-skills
    context and its notice instead of failing the whole SessionStart."""
    cover(code_memory, repo, "source.py", "Source holds alpha")
    stock = Path(stock_file(code_memory, repo))
    state = json.loads(stock.read_text())
    state["now"] = "not-a-number"
    stock.write_text(json.dumps(state))
    enabled = dict(code_memory, TE_MICROSKILLS="envfacts")
    store_for(enabled, repo).write("injection.json", {"rendered": "- existing learned fact\n"})

    res = start(enabled, repo, "broken-stock", tmp_path)

    assert res["hookSpecificOutput"]["additionalContext"] == "- existing learned fact\n"
    assert "added 1 learned fact(s)" in res["systemMessage"]
    assert "Code Memory entry is held" not in res["systemMessage"]


def test_a_host_with_no_post_tool_channel_is_not_told_what_it_cannot_receive(
        code_memory, repo, tmp_path):  # noqa: F811
    """Codex has no post-tool context channel, so no entry can follow its calls: the line that
    promises one is not shown there, while the same repository's Claude Code session, whose
    stock can be delivered, is told."""
    from tokeneconomizer.plugin.hosts import Codex
    cover(code_memory, repo, "source.py", "Source holds alpha", host=Codex())
    assert "systemMessage" not in start(code_memory, repo, "n1", tmp_path, host="codex")
    cover(code_memory, repo, "other.py", "Other holds beta")
    assert "1 Code Memory entry is held" in start(code_memory, repo, "n2", tmp_path)["systemMessage"]
