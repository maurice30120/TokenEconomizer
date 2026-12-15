"""An ambiguous bare file name names nothing (#220 Lot 2).

Maintainer decision (15/12/2026): *if it is ambiguous, nothing is injected on the basis of that
mention.* A bare file name sitting in free text -- a `grep` pattern, a `cat` argument -- names
its file only when the workspace holds exactly one file carrying that name. When it holds two
homonyms the mention names nothing, and that holds for every homonym, including the ones no
Code Memory covers: the rule is about the workspace, never about the stock.

What does not change is the resolution of explicit and call-directory-relative paths: a written
path that resolves to one file inside the workspace still names it, and the ranking
(symbol, then full path, then bare name) is untouched -- the ambiguity rule is a veto on the
weakest signal, never a fourth rank.
"""
import json
from pathlib import Path

import pytest

from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

DJANGO = "django/db/models/base.py"
BACKENDS = "django/template/backends/base.py"


@pytest.fixture
def workspace(tmp_path):
    """A workspace holding two files named `base.py`, in the ticket's own layout."""
    root = tmp_path / "w"
    for rel in (DJANGO, BACKENDS):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("class Model:\n    pass\n")
    return root


def _signals(*paths):
    """Nameable signals for the covered files, as `Code Memory.nameable` gives a file triple."""
    return [(path, path, "file") for path in paths]


def _names(payload, signals, cwd, root):
    """The paths a tool call names, through the one seam both callers share."""
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    p = dict(payload, hook_event_name="PostToolUse", tool_response={"content": "ok"})
    return [m[1] for m in named_files(Host(), p, signals, cwd=str(cwd), root=str(root))]


def _bash(command):
    return {"tool_name": "bash", "tool_input": {"command": command}}


def test_an_ambiguous_bare_name_names_nothing_even_when_one_homonym_is_covered(workspace):
    """`cat base.py` from the root: the workspace holds two `base.py`, only one is covered."""
    assert _names(_bash("cat base.py"), _signals(DJANGO), workspace, workspace) == []


def test_an_ambiguous_bare_name_names_nothing_when_every_homonym_is_covered(workspace):
    assert _names(_bash("grep -n Model base.py"),
                  _signals(DJANGO, BACKENDS), workspace, workspace) == []


def test_the_homonym_counts_even_when_no_code_memory_covers_it(workspace):
    """The second `base.py` carries no entry: the rule is about the workspace, not the stock."""
    assert _names(_bash("cat base.py"), _signals(BACKENDS), workspace, workspace) == []


def test_a_path_written_in_the_call_still_designates_its_one_file(workspace):
    """The existing resolution of explicit and call-directory-relative paths is kept: a written
    path that resolves to one file inside the workspace names it, ranked above a bare name."""
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    signals = _signals(DJANGO, BACKENDS)
    p = {"hook_event_name": "PostToolUse", "tool_response": {"content": "ok"},
         "tool_name": "bash"}
    bash = dict(p, tool_input={"command": f"cat {DJANGO}"})
    assert named_files(Host(), bash, signals, cwd=str(workspace),
                       root=str(workspace)) == [(DJANGO, DJANGO, 2, "file")]
    # A relative path resolves against the call's directory, so it names that one file.
    here = dict(p, tool_input={"command": "cat ./base.py"})
    assert named_files(Host(), here, signals, cwd=str(workspace / "django/db/models"),
                       root=str(workspace)) == [(DJANGO, DJANGO, 1, "file")]
    # A structured path is one file by construction.
    read = dict(p, tool_name="read", tool_input={"path": "base.py"})
    assert named_files(Host(), read, signals, cwd=str(workspace / "django/db/models"),
                       root=str(workspace)) == [(DJANGO, DJANGO, 1, "file")]


def test_a_bare_name_the_workspace_holds_once_still_names_its_file(tmp_path):
    """The veto is about ambiguity alone: one `base.py` in the workspace keeps the weak signal
    the bare name has always been, below a symbol and below a full path."""
    root = tmp_path / "w"
    (root / "db").mkdir(parents=True)
    (root / "db/base.py").write_text("x = 1\n")
    assert _names(_bash("cat base.py"), _signals("db/base.py"), root, root) == ["db/base.py"]
    from tokeneconomizer.code_memory.mentions import named_files
    from tokeneconomizer.plugin.hosts import Host
    signals = [("Model", "db/base.py", "symbol"), ("db/base.py", "db/base.py", "file")]
    p = {"hook_event_name": "PostToolUse", "tool_response": {"content": "ok"},
         "tool_name": "bash", "tool_input": {"command": "grep -n Model base.py"}}
    assert named_files(Host(), p, signals, cwd=str(root), root=str(root)) == [
        ("Model", "db/base.py", 3, "symbol"), ("db/base.py", "db/base.py", 1, "file")]


def test_a_root_that_is_not_on_disk_keeps_the_answer_it_gave_before():
    """A workspace with no tree to read holds no other file by that name: the seam's existing
    answers -- the ones its tests pin -- are unchanged for them."""
    assert _names(_bash("cat base.py"), _signals(DJANGO), "/w", "/w") == [DJANGO]


def test_a_homonym_the_walk_never_reads_does_not_make_a_name_ambiguous(tmp_path):
    """A dependency or build tree is not workspace source: a `base.py` inside one does not
    shadow the file the call means."""
    root = tmp_path / "w"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg/base.py").write_text("x = 1\n")
    (root / "node_modules/dep").mkdir(parents=True)
    (root / "node_modules/dep/base.py").write_text("x = 2\n")
    (root / ".git").mkdir(parents=True)
    (root / ".git/base.py").write_text("x = 3\n")
    assert _names(_bash("cat base.py"), _signals("pkg/base.py"), root, root) == ["pkg/base.py"]


def test_one_file_reached_twice_through_a_symlink_is_not_a_homonym(tmp_path):
    """Two spellings of one file are one file, as they are for every other resolution here."""
    root = tmp_path / "w"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg/base.py").write_text("x = 1\n")
    (root / "alias").mkdir()
    (root / "alias/base.py").symlink_to(root / "pkg/base.py")
    assert _names(_bash("cat base.py"), _signals("pkg/base.py"), root, root) == ["pkg/base.py"]


def test_a_workspace_too_large_to_search_names_nothing(tmp_path):
    """The scan is bounded: a tree it stops in is undecidable, and an undecidable name injects
    nothing -- the same answer an ambiguous one gets."""
    from tokeneconomizer.code_memory.workspace import Workspace
    root = tmp_path / "w"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg/base.py").write_text("x = 1\n")
    (root / "bulk").mkdir()
    for n in range(5):
        (root / f"bulk/f{n}.py").write_text("x = 1\n")
    assert Workspace(root, cap=2).ambiguous("pkg/base.py") is True
    assert Workspace(root, cap=20_000).ambiguous("pkg/base.py") is False


def test_a_name_is_looked_up_once_per_call(tmp_path, monkeypatch):
    """Two homonyms of the same name cost one walk, not two: the call asks each name once."""
    import tokeneconomizer.code_memory.workspace as workspace_mod
    root = tmp_path / "w"
    for rel in (DJANGO, BACKENDS):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x = 1\n")
    walks, real = [], workspace_mod.os.walk

    def counting(*args, **kwargs):
        walks.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(workspace_mod.os, "walk", counting)
    assert _names(_bash("cat base.py"), _signals(DJANGO, BACKENDS), root, root) == []
    assert len(walks) == 1


def test_a_workspace_question_that_cannot_be_answered_names_nothing_and_costs_no_other_mention(
        tmp_path, monkeypatch):
    """The fail-closed answer, applied to this question alone: a name that cannot be shown to
    designate one file injects nothing (not the hook's fail-open boundary, which logs), and
    the call's other mentions are still named."""
    import tokeneconomizer.code_memory.mentions as mentions_mod

    class Broken(mentions_mod.Workspace):
        def ambiguous(self, file):
            raise OSError("no answer here")

    monkeypatch.setattr(mentions_mod, "Workspace", Broken)
    root = tmp_path / "w"
    for rel in (DJANGO, BACKENDS, "pkg/app.py"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x = 1\n")
    named = _names(_bash(f"cat base.py {DJANGO} pkg/app.py"),
                   _signals(DJANGO, BACKENDS, "pkg/app.py"), root, root)
    assert named == [DJANGO, "pkg/app.py"]        # the written path ranks above the name


# ---- the trigger, end to end ----------------------------------------------------------------
CARD = "Base holds the row state"


def test_a_homonymous_mention_delivers_nothing_at_the_hook_and_the_path_still_does(
        tmp_path, env, repo, monkeypatch):
    """The whole chain: an ambiguous bare name puts no card in front of the model, and no
    `code_memory` event in the ledger; the same card still arrives when the call writes the
    path that designates the file."""
    pytest.importorskip("tree_sitter_language_pack")
    from tests.test_code_memory_workflow import learn_code_memory
    paths = {DJANGO: "class Model:\n    pass\n", BACKENDS: "class Backend:\n    pass\n"}
    for rel, code in paths.items():
        (Path(repo) / rel).parent.mkdir(parents=True, exist_ok=True)
        (Path(repo) / rel).write_text(code)
    enabled = learn_code_memory(
        tmp_path, env, repo, monkeypatch, paths,
        [{"id": "base", "claim": CARD, "source": DJANGO, "symbol": "Model"}])

    def post(command, sid):
        call(enabled, {"hook_event_name": "SessionStart", "source": "startup",
                       "session_id": sid, "cwd": repo})
        return call(enabled, {
            "hook_event_name": "PostToolUse", "session_id": sid, "cwd": repo,
            "tool_name": "Bash", "tool_input": {"command": command},
            "tool_response": {"content": "ok"}})

    assert post("grep -n pass base.py", "amb") == {}       # the symbol is not named
    store = store_for(enabled, repo)
    assert not [e for e in store.read_lines("events.jsonl") if e["kind"] == "code_memory"]
    assert not store.read("sessions/amb.json").get("files_named")

    out = post(f"cat {DJANGO}", "explicit")
    assert CARD in json.dumps(out)
    assert store.read("sessions/explicit.json").get("files_named") == [DJANGO]
    (entry,) = [e for e in store.read_lines("events.jsonl") if e["kind"] == "code_memory"]
    assert (entry["signal"], entry["trigger"], entry["when"]) == (DJANGO, "tool",
                                                                 "after_call")
