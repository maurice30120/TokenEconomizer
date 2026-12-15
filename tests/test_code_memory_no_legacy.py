"""No spelling from before the rename is read anywhere (spec #189, #220).

The rename that made this mechanism Code Memory left no alias, no migration and no reader of the
old state: an install that holds only the old stocks starts with an empty Code Memory stock, and
the old files are not read, migrated, modified or deleted. Neither are the older session keys,
the ledger's old row key, the old settings and environment variables, the old command or the
installer's old flag: nothing of it can turn Code Memory on.

Every old spelling below is data written by a test, not a name the product or the harness knows.
"""
import json
import os
from pathlib import Path

import pytest

from tests.test_code_memory_state import context_of
from tests.test_live_hooks import call, env, repo, store_for  # noqa: F401

# The directories an install that predates the rename filed its state under.
FORMER_STOCK_DIR = "knowledge_state"
FORMER_CAPTURES_DIR = "knowledge_captures"

# A stock the pre-rename name learned: one active entry, and the sessions that folded it.
OLD_STOCK = {
    "now": 3,
    "facts": {"old-read": {
        "spec": {"id": "old-read", "claim": "An entry the pre-rename install learned",
                 "injection": "An entry the pre-rename install learned", "rev": 1,
                 "sources": [], "detector": {},
                 "proof": [{"path": "source.py", "kind": "symbol", "symbol": "observed"}]},
        "life": {"key": "old-read", "high": False, "drift": True, "state": "ACTIVE",
                 "confirms": [[1, ["source.py"]]], "contradicts": [], "fire_num": 1,
                 "fire_den": 1, "promoted_at": 1, "retired_at": None}}},
}


@pytest.fixture
def memory(env):
    """Code Memory on, and nothing else, so only its own state is in play."""
    return dict(env, TE_CODE_MEMORY="on", TE_MICROSKILLS="off", TE_LOOPGUARD="off",
                TE_TOOLPRUNE="off")


def former_stock(ctx):
    """The stock file a pre-rename install left, filed under the file name this version derives.

    The repository's own key names it, so a reader that falls back to the former directory finds
    a stock it can open -- which is the only way that fallback is observable at all.
    """
    from tokeneconomizer.code_memory.paths import stock_path
    directory = Path(ctx.mech_dir) / FORMER_STOCK_DIR
    directory.mkdir(parents=True)
    path = directory / os.path.basename(stock_path(ctx.mech_dir, ctx.repo.key))
    path.write_text(json.dumps(OLD_STOCK))
    return path


# ---- the stock directory ----------------------------------------------------------------
def test_a_stock_under_the_former_directory_is_not_read_even_under_the_current_file_name(
        memory, repo):  # noqa: F811
    """An install holding only the old stock starts EMPTY: nothing loads it, and no inspection
    sees it -- the file keeps every byte it has, and no current stock is created either."""
    from tokeneconomizer.code_memory import cli as memory_cli
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(memory, repo)
    old = former_stock(ctx)
    before = old.read_bytes()

    stage = CodeMemory.load(ctx.repo.key, ctx.mech_dir)
    assert (stage.now, stage.facts) == (0, {})
    assert not memory_cli.has_state(ctx.repo.key, ctx.mech_dir)
    assert memory_cli.state_summary(ctx.repo.key, ctx.mech_dir) == {
        "sessions_folded": 0, "stored": 0, "active": 0}
    assert old.read_bytes() == before
    assert os.listdir(old.parent) == [old.name]


# ---- the capture directory --------------------------------------------------------------
def test_the_fold_reads_no_capture_directory_under_the_former_name(
        tmp_path, memory, repo, monkeypatch):  # noqa: F811
    """A session captured by an install that predates the rename folds with NO captures: the fold
    opens `code_memory_captures/` and nothing else, so the old directory proves no read and keeps
    every byte it has."""
    from types import SimpleNamespace
    from tokeneconomizer.code_memory import capture
    from tokeneconomizer.code_memory.fold import fold_code_memory
    from tokeneconomizer.code_memory.stage import CodeMemory
    ctx = context_of(memory, repo)
    current = Path(capture.session_dir(ctx.store, "s1"))
    current.mkdir(parents=True)
    (current / "index.json").write_text("{}")
    former = Path(ctx.store.path(FORMER_CAPTURES_DIR, current.name))
    former.parent.mkdir(parents=True, exist_ok=True)
    current.rename(former)
    before = (former / "index.json").read_bytes()

    seen = {}
    monkeypatch.setattr(CodeMemory, "update",
                        lambda self, *a, **kwargs: seen.update(kwargs))
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("{}\n")
    fold_code_memory(ctx, SimpleNamespace(env_vocabulary=lambda: {}), str(transcript), "s1")

    assert seen["captures"] == str(current), "the fold read a directory the rename left behind"
    assert (former / "index.json").read_bytes() == before
