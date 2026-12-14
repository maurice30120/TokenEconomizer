"""Where Code Memory keeps a logical repository's stock, and the identity it files it under.

The stock belongs to the logical REPOSITORY, not to a checkout of it. A stage is filed under the
repository's native identity (`plugin.paths.repo_identity`, its `RepoId.key`): the normalized
`origin` remote when it has one -- one key for every clone, linked worktree and re-clone of that
repository -- else the real path of its main checkout, else the directory the session runs in.
A Code Memory learned in one checkout is therefore found from the other checkouts of the same
repository, and never from another repository or another host, whose state is another store.

The path is built in one place -- here -- so the distiller that writes it, the fold that loads
it and the CLI that inspects it cannot disagree. Building it is pure: the directory a writer
needs is created by that writer, so inspecting a repository Code Memory never learned in leaves
nothing behind.

The file name is a compatibility surface for the stock's own shape only. Before the stock was
shared, every checkout was filed under its own path (`workspace_id` below), and those files keep
their name and stay exactly where they are: no version of this one reads, migrates, converts or
deletes them, and no key it derives for a repository can equal theirs. `workspace_id` remains
the key a benchmark series is filed under, which the harness names for itself.

The directory is a compatibility surface of the rename (spec #189): the stock now lives in
`code_memory_state`, and one an install filed under the former name -- `FORMER_STATE_SUBDIR`
below -- is READ, by `read_path`, and never written again, converted, migrated in place or
deleted: the first save after the upgrade writes the current directory beside it, with
everything the load carried over.
"""
import hashlib
import os

from ..names import repo_filename

STATE_SUBDIR = "code_memory_state"
# The directory this stock lived in before the rename. `read_path` opens a stock filed there
# while no current one exists; nothing here writes it, converts it, moves it or deletes it.
FORMER_STATE_SUBDIR = "knowledge_state"     # deprecated alias, read only (spec #189)


def stock_path(mechanism_dir, key):
    """Where Code Memory keeps the stock filed under `key` -- a logical repository's native
    identity (`RepoId.key`), or a benchmark series' own name for its stock:
    `code_memory_state/<key>.json` under the mechanisms' state directory. Pure: nothing is
    created."""
    return os.path.join(mechanism_dir, STATE_SUBDIR, repo_filename(key) + ".json")


def former_stock_path(mechanism_dir, key):
    """Where an install that predates the rename filed the stock of `key` (see
    `FORMER_STATE_SUBDIR`). Pure: nothing is created, and nothing is ever written there."""
    return os.path.join(mechanism_dir, FORMER_STATE_SUBDIR, repo_filename(key) + ".json")


def read_path(mechanism_dir, key):
    """The stock file a read opens: this stage's own, or -- while the upgrade has written none
    yet -- the one an earlier install filed under the former directory (spec #189). Pure, as
    `stock_path` is: a reader that finds nothing creates nothing."""
    current = stock_path(mechanism_dir, key)
    if os.path.exists(current):
        return current
    former = former_stock_path(mechanism_dir, key)
    return former if os.path.exists(former) else current


def workspace_id(repo, workspace):
    """A repository's label and a digest of a workspace's real path.

    This is the identity an earlier version filed one checkout's Code Memory under, so the files
    it wrote keep their name and are never read again; a benchmark series still keys its own
    stock with it, over the series' results root rather than a checkout."""
    key = hashlib.sha256(os.fsencode(os.path.realpath(workspace))).hexdigest()
    return repo + "--" + key
