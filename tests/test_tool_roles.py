"""`tool_roles`: a person gives a tool the mechanisms do not know by name the role of a
built-in one, so an MCP server's edit tool counts as an edit and its shell tool's commands are
read as shell text."""
import pytest

from fixtures import write_claude_transcript
from tokeneconomizer.loopguard.state import SpiralState, canon_tool
from tokeneconomizer.microskills import observe
from tokeneconomizer.plugin.config import LiveConfig
from tokeneconomizer.microskills.distiller import build_digest
from tokeneconomizer.trace import parse_tool_role, set_tool_roles, tool_kind

SERENA = ["mcp__serena__replace_content=edit", "mcp__serena__replace_symbol_body=edit",
          "mcp__serena__insert_*_symbol=edit",
          "mcp__serena__execute_shell_command=shell", "mcp__serena__read_file=read"]


@pytest.fixture
def roles():
    set_tool_roles(SERENA)
    yield
    set_tool_roles(())


def test_an_entry_names_a_tool_and_a_known_role():
    assert parse_tool_role("mcp__serena__replace_content=edit") == (
        "mcp__serena__replace_content", "edit")
    assert parse_tool_role(" mcp__X__* = Shell ") == ("mcp__x__*", "shell")
    for bad in ("mcp__serena__replace_content", "=edit", "mcp__x__y=write"):
        assert parse_tool_role(bad) is None


def test_the_setting_rejects_a_malformed_entry():
    c = LiveConfig()
    assert c.set("tool_roles", ",".join(SERENA))
    assert c.tool_roles == SERENA
    assert not c.set("tool_roles", "mcp__serena__replace_content=write")
    assert c.tool_roles == SERENA and "tool_roles" in c.warnings[-1]


def test_without_a_role_a_tool_reads_as_itself():
    set_tool_roles(())
    assert tool_kind("mcp__serena__replace_content") == "mcp__serena__replace_content"
    assert canon_tool("mcp__serena__replace_content") == "mcp__serena__replace_content"


def test_a_role_maps_to_the_built_in_tool(roles):
    assert tool_kind("mcp__serena__replace_content") == "edit"
    assert tool_kind("mcp__serena__replace_symbol_body") == "edit"
    assert tool_kind("mcp__serena__insert_after_symbol") == "edit"       # the pattern matches
    assert canon_tool("mcp__serena__execute_shell_command") == "bash"
    assert canon_tool("mcp__serena__read_file") == "view"
    assert (tool_kind("mcp__serena__find_referencing_symbols")
            == "mcp__serena__find_referencing_symbols")
    assert tool_kind("mcp__serena__list_dir") == "mcp__serena__list_dir"


def test_the_loop_guard_counts_an_mcp_edit(roles):
    s = SpiralState()
    for _ in range(3):
        s.update("mcp__serena__replace_content",
                 {"relative_path": "src/app.py", "needle": "a", "repl": "b"}, "OK")
    assert s.edit_counts == {"app.py": 3}


def test_micro_skills_read_an_mcp_shell_tool_and_edit_tool(roles, tmp_path):
    p = write_claude_transcript(str(tmp_path / "t.jsonl"), [
        ("mcp__serena__replace_content", {"relative_path": "pkg/mod.py"}, "OK"),
        ("mcp__serena__execute_shell_command", {"command": "uv run pytest -q"}, "1 passed"),
    ])
    digest = observe.observe_task(p)
    assert digest["edited"] == ["mod.py"]
    assert [o.intent for o in digest["obs"]] == ["run_tests"]


def test_a_host_namespace_is_stripped_to_the_built_in_tool():
    """Vibe spells a local tool `file_system.bash`: every mechanism compares against `bash`,
    `edit` and `read_file`, so the namespace cannot survive into the call list."""
    set_tool_roles(())
    assert tool_kind("file_system.bash") == "bash"
    assert tool_kind("file_system.edit") == "edit"
    assert tool_kind("file_system.read_file") == "read_file"
    # A connector keeps its own namespace: nothing reads it as a built-in.
    assert tool_kind("connector_web_search.open_url") == "connector_web_search.open_url"


def test_a_role_may_be_stated_with_the_name_the_host_emits():
    """`file_system.bash=shell` is the pilot's real setting (`tests/drivers/vibe_local.py`).

    A person writes a `tool_roles` entry with the name their session log shows, which for Vibe
    is the namespaced one; the entry is therefore matched against the name the host emitted as
    well as against the bare one. Matched only after the namespace was stripped, an entry
    spelled that way silently matched nothing. What the function RETURNS stays the bare name
    (or a role's built-in tool), so nothing downstream ever sees a namespace.
    """
    set_tool_roles(["file_system.bash=shell"])
    try:
        # The real entry: the shell tool Vibe emits is still the shell.
        assert tool_kind("file_system.bash") == "bash"
        assert canon_tool("file_system.bash") == "bash"
        # An entry stated with the BARE name keeps working.
        assert tool_kind("bash") == "bash"
        # Nothing else moves: the other Vibe tools and the other hosts read as they did.
        assert tool_kind("file_system.read_file") == "read_file"
        assert tool_kind("file_system.search_replace") == "search_replace"
        assert canon_tool("file_system.write_file") == "create"
        assert tool_kind("mcp__serena__execute_shell_command") == (
            "mcp__serena__execute_shell_command")
        assert tool_kind("connector_web_search.open_url") == "connector_web_search.open_url"
    finally:
        set_tool_roles(())


def test_a_role_on_the_emitted_name_reaches_the_tool_it_names():
    """The entry has to TAKE EFFECT, not merely be tolerated: proof on a tool whose bare name is
    not the built-in one, which is the only way a match is observable at all."""
    set_tool_roles(["file_system.read_file=read", "file_system.search_replace=edit"])
    try:
        assert tool_kind("file_system.read_file") == "read"
        assert canon_tool("file_system.read_file") == "view"    # the role's built-in tool
        assert tool_kind("file_system.search_replace") == "edit"
        # A name the entries do not cover is untouched.
        assert tool_kind("file_system.write_file") == "write_file"
    finally:
        set_tool_roles(())


def test_a_namespaced_stream_counts_commands_and_edits(tmp_path):
    """The regression this guards: a Vibe stream folded to `n_cmds: 0` and no edited file, so
    the Code Memory arm billed a proposer that grounded nothing."""
    set_tool_roles(())
    p = write_claude_transcript(str(tmp_path / "t.jsonl"), [
        ("file_system.bash", {"command": "npm run build"}, "ok"),
        ("file_system.edit", {"file_path": "src/app.js"}, "ok"),
    ])
    digest = build_digest("calculator", p, "task-1", True, generic=True)
    assert digest["n_cmds"] == 1
    assert digest["edited_files"] == ["app.js"]
