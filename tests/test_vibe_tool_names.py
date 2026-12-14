"""The local tools Vibe 3.2.1 names, as every mechanism has to read them (#100).

Vibe spells its own tools with a `file_system.` namespace, and two of the writes it emits were
unknown to the mechanisms: `search_replace` (1 181 calls on the sessions measured here) and
`write_file` (351). The argument shapes below are the ones a native session emits -- `file_path`
for `edit` and `search_replace`, `path` for `write_file` -- so the keys are the measured ones,
not a guess. Left unread, a Vibe fold showed 0 commands and 0 edited files, and the Code Memory
arm billed a proposer that grounded nothing.
"""
from fixtures import write_claude_transcript
from tokeneconomizer.loopguard.state import SpiralState, canon_tool
from tokeneconomizer.microskills.distiller import build_digest, load_calls
from tokeneconomizer.microskills.lifecycle import edited_files, edited_pyfiles
from tokeneconomizer.trace import set_tool_roles

VIBE_CALLS = [
    ("file_system.bash", {"command": "npm run build"}, "built"),
    ("file_system.read_file", {"limit": 40, "path": "src/app.js"}, "app"),
    ("file_system.edit", {"file_path": "src/app.js",
                          "old_string": "a", "new_string": "b"}, "ok"),
    ("file_system.search_replace",
     {"content": [{"new_str": "b", "old_str": "a", "replace_all": False}],
      "file_path": "src/util.js"}, "ok"),
    ("file_system.write_file", {"content": "print(1)\n", "path": "pkg/new.py"}, "ok"),
]


def test_a_vibe_stream_counts_its_command_and_its_two_unknown_writes(tmp_path):
    set_tool_roles(())
    p = write_claude_transcript(str(tmp_path / "vibe.jsonl"), VIBE_CALLS)
    digest = build_digest("calculator", p, "task-1", True, generic=True)
    assert digest["n_cmds"] == 1
    assert digest["edited_files"] == ["app.js", "new.py", "util.js"]


def test_the_experiments_python_counter_reads_the_two_vibe_writes(tmp_path):
    set_tool_roles(())
    p = write_claude_transcript(str(tmp_path / "vibe.jsonl"), VIBE_CALLS)
    calls = load_calls(p)
    assert edited_pyfiles(calls) == {"new.py"}
    assert edited_files(calls) == {"app.js", "new.py", "util.js"}


def test_the_loop_guard_reads_the_vibe_writes_as_an_edit_and_a_create():
    set_tool_roles(())
    assert canon_tool("file_system.bash") == "bash"
    assert canon_tool("file_system.search_replace") == "edit"
    assert canon_tool("file_system.write_file") == "create"


def test_the_loop_guard_counts_the_files_a_vibe_write_edited():
    set_tool_roles(())
    s = SpiralState()
    for name, args, res in VIBE_CALLS:
        s.update(name, args, res)
    assert s.edit_counts == {"app.js": 1, "new.py": 1, "util.js": 1}
    assert s.edit_order == ["app.js", "util.js", "new.py"]
