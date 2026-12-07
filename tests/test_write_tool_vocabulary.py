"""One definition for the tools that WRITE a file (#100, found by the review of #99).

Three lists had drifted apart: the loop guard's `_EDIT_TOOLS`, the canonical-name map beside it,
and the micro-skills fold's `WRITE_TOOLS`. The first two spelled the in-place edit
`str_replace`, the third `str_replace_editor`, so one session could report a file edited to one
mechanism and untouched to the other. The vocabulary now lives once, in
`tokeneconomizer.trace.calls`, and both readers derive from it.

The union pinned below is what the two readers accepted BETWEEN them before the consolidation,
read off those three lists rather than guessed:

  * the loop guard accepted `edit`, `multiedit`, `str_replace`, `apply_patch`,
    `search_replace`, `write`, `create` and `write_file`, each folded to its canonical
    `edit`/`create` first;
  * the micro-skills fold accepted `edit`, `multiedit`, `write`, `create`,
    `str_replace_editor`, `search_replace` and `write_file`, plus `apply_patch` through its
    own `paths` branch.

`str_replace_editor` is the one only the fold knew. Both read the whole list now, which is what
makes the two counts of edited files agree; a name that leaves this list silently stops counting
as an edit for one of them.
"""
import pytest

from tokeneconomizer.loopguard.state import SpiralState
from tokeneconomizer.microskills import lifecycle
from tokeneconomizer.microskills.lifecycle import edited_files, edited_pyfiles
from tokeneconomizer.trace import calls
from tokeneconomizer.trace.calls import WRITE_TOOLS

# Every write tool, with the argument shape it names its file in: `apply_patch` lists them, and
# the hosts spell a single one `file_path` (Claude Code, Vibe's `edit`/`search_replace`) or
# `path` (Vibe's `write_file`, Codex).
WRITES = {
    "edit": {"file_path": "src/mod.py"},
    "multiedit": {"file_path": "src/mod.py"},
    "str_replace": {"file_path": "src/mod.py"},
    "str_replace_editor": {"path": "src/mod.py"},
    "search_replace": {"file_path": "src/mod.py"},
    "apply_patch": {"paths": ["src/mod.py"]},
    "write": {"file_path": "src/mod.py"},
    "create": {"path": "src/mod.py"},
    "write_file": {"path": "src/mod.py"},
}


def test_the_write_vocabulary_is_the_union_and_lives_once():
    """The list is the union, and it is one object: the fold's is the trace package's."""
    assert set(WRITE_TOOLS) == set(WRITES)
    assert set(WRITE_TOOLS.values()) == {"edit", "create"}, "a write reads as edit or create"
    assert lifecycle.WRITE_TOOLS is calls.WRITE_TOOLS, \
        "the fold derives the vocabulary; a second copy is how the two drifted apart"


@pytest.mark.parametrize("tool", sorted(WRITES))
def test_both_readers_count_every_write_tool(tool):
    """One file edited, counted once by the loop guard AND once by the fold."""
    args = dict(WRITES[tool])
    state = SpiralState()
    state.update(tool, args, "OK")
    assert state.edit_counts == {"mod.py": 1}
    assert state.edit_order == ["mod.py"]
    assert edited_pyfiles([(tool, dict(WRITES[tool]), "OK")]) == {"mod.py"}
    assert edited_files([(tool, dict(WRITES[tool]), "OK")]) == {"mod.py"}


def test_a_read_is_not_a_write():
    """`read_file` is deliberately not a write: Copilot names a tool that too, and it keeps its
    own content-tool behavior in the loop guard."""
    for read in ("read_file", "view", "bash", "grep"):
        assert read not in WRITE_TOOLS, read
        state = SpiralState()
        state.update(read, {"path": "src/mod.py", "command": "ls"}, "OK")
        assert state.edit_counts == {}, read
        assert edited_files([(read, {"path": "src/mod.py"}, "OK")]) == set(), read
