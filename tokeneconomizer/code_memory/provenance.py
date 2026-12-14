"""Where a session's reads happened: the physical root each observation is proved against.

A session is pinned to one checkout (its primary root), and a Code Memory proof is a path and a
version relative to the root the read was made in. An agent may also read a file of another
checkout of the same logical repository -- two worktrees of one clone, or a clone and its
worktree -- and then the proof must be built against THAT checkout, from the capture taken when
that read returned: the same relative path in two checkouts is two different files, and one
root's version proves nothing about the other's.

The roots a session's reads may be attributed to are therefore not guessed here. The caller
attests them: the plugin's native repository identity when it folds a session, the harness for a
benchmark attempt (`docs/adr/0005-attested-benchmark-workspaces.md`). `Scope(root)` -- a session's
own checkout alone -- is what a caller that attests nothing gets, and it is exactly what every
reader resolved before this module existed. What this module decides on its own is only what is
checkable from the file system: which attested root holds the read's real target, and whether
that target belongs to the root at all.
"""
import os


def _real(path):
    """A path's real spelling, symlinks resolved; None when it does not name one."""
    try:
        return os.path.realpath(path)
    except (OSError, TypeError, ValueError):
        return None


def _contains(root, target):
    """Whether `target` really sits inside `root`; both are already real paths."""
    try:
        return os.path.commonpath([root, target]) == root
    except ValueError:      # another drive on Windows: no common path exists
        return False


def _nested_checkout(root, target):
    """Whether a checkout nested below `root` holds `target`: a submodule, or another clone
    inside the tree. Its code is another repository's, whatever root it physically sits in."""
    current = target if os.path.isdir(target) else os.path.dirname(target)
    while current and current != root and _contains(root, current):
        if os.path.exists(os.path.join(current, ".git")):
            return True
        parent = os.path.dirname(current)
        if parent == current:
            return False
        current = parent
    return False


class Scope:
    """The roots one session's reads may be attributed to, most specific first.

    `primary` is the checkout the session runs in; `others` are the roots the caller attests in
    addition -- another checkout of the same logical repository, or the workspace a harness
    attests for one benchmark attempt. Roots are compared and reported by their real path, so the
    same checkout reached through a symlink is one root, and a read is attributed to the most
    specific root that really contains its target. A target no root contains -- another
    repository, a path outside them all, a symlink whose real target leaves them -- and a target
    inside a checkout nested below its root are attributed to nothing: they are not this
    session's evidence.
    """

    def __init__(self, primary=None, others=()):
        roots = []
        for root in (primary, *others):
            real = _real(root) if isinstance(root, (str, os.PathLike)) and root else None
            if real and real not in roots:
                roots.append(real)
        self.primary = _real(primary) if isinstance(primary, (str, os.PathLike)) and primary \
            else None
        self.roots = tuple(roots)

    def origin(self, target):
        """The attested root a read of `target` belongs to, or None when it belongs to none."""
        real = _real(target) if isinstance(target, (str, os.PathLike)) and target else None
        if real is None:
            return None
        found = None
        for root in self.roots:
            if _contains(root, real) and (found is None or len(root) > len(found)):
                found = root
        if found is None or _nested_checkout(found, real):
            return None
        return found

    def holds(self, root):
        """Whether `root` is one of this scope's roots, as the real path it is recorded under."""
        real = _real(root) if isinstance(root, (str, os.PathLike)) and root else None
        return real in self.roots

    def __repr__(self):
        return f"Scope(primary={self.primary!r}, others={self.roots[1:]!r})"
