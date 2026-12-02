"""Where Knowledge keeps one checkout's state, and the identity it files it under.

The path is built in one place -- here -- so the distiller that writes it, the fold that loads
it and the CLI that inspects it cannot disagree. Building it is pure: the directory a writer
needs is created by that writer, so inspecting a repository Knowledge never learned in leaves
nothing behind. Both the file name and the state subdirectory are a compatibility surface: a
Knowledge learned by an earlier version stays exactly where it was.
"""
import hashlib
import os

from ..names import repo_filename

STATE_SUBDIR = "knowledge_state"


def workspace_id(repo, workspace):
    """The identity one checkout's Knowledge is filed under: the repository's label and a
    digest of the workspace's real path, so two clones of one repository keep their own
    proofs."""
    key = hashlib.sha256(os.fsencode(os.path.realpath(workspace))).hexdigest()
    return repo + "--" + key


def state_path(mechanism_dir, key):
    """Where Knowledge keeps the state filed under `key` -- a workspace id
    (`workspace_id`): `knowledge_state/<key>.json` under the mechanisms' state directory.
    Pure: nothing is created."""
    return os.path.join(mechanism_dir, STATE_SUBDIR, repo_filename(key) + ".json")
