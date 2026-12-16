"""What the workspace itself holds: the questions a mention asks of the tree it is made in.

A mention names a file, and one question about a file cannot be answered by the stock: whether
*two* files of the workspace carry the same name. The maintainer's decision for an ambiguous
bare name is that it names nothing (#220 Lot 2), so the answer is asked of the tree, once per
name, and never of the Code Memories: injection must not depend on which homonym happens to
have entries.

The walk is the only filesystem scan Code Memory does inside a hook, so it is bounded three
ways: it never descends a directory it cannot mean (dependency and build trees, VCS metadata),
it stops as soon as two files carry the name -- one more than the question needs -- and it stops
after `SCAN_CAP` files, answering "ambiguous". A tree too large to be sure about is exactly the
case the decision covers: an ambiguous name injects nothing, so an undecidable one injects
nothing either. It fails the same way: anything going wrong while looking -- an unreadable
subdirectory, an absent root, a path it cannot decode -- answers "ambiguous" and the hook carries
on with its other mentions, never with a guess. `_scan` takes `os.walk`'s errors for that reason:
a walk that silently skipped a subtree it could not list would hide a homonym and make a name look
unique.

`realpath` and `normcase` are what the mention seam already uses, so a name reached twice
through a symlink is one file, not a homonym, and the case-insensitive comparison follows the
matcher, which matches a bare name case-insensitively.
"""
import os

# Directories that never hold workspace source: VCS metadata, dependency and build trees,
# virtual environments, tool caches. Pruning them keeps the walk to what a mention can mean.
PRUNED = frozenset({
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    "target", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", ".next", ".gradle",
})

# Files the walk may read before it stops: a workspace larger than this is not decided about.
SCAN_CAP = 20_000


def basename(path):
    """The file name a workspace-relative path ends in, case-folded for the matcher's sake."""
    return (path or "").replace("\\", "/").rsplit("/", 1)[-1].casefold()


def _real(path):
    return os.path.normcase(os.path.realpath(path))


class Workspace:
    """A workspace tree, asked which of its files carry a name: one walk per name, and the
    answer reused for every signal of that name -- a call naming `base.py` costs one walk, not
    one per homonym."""

    def __init__(self, root, cap=SCAN_CAP):
        self.root = root or ""
        self.cap = cap
        self._named = {}          # file name -> (up to two real paths carrying it, certain?)

    def ambiguous(self, file):
        """Does another file under the workspace carry this workspace-relative `file`'s name?
        A name the scan could not be sure about answers yes: a mention that cannot be shown to
        designate one file designates none."""
        name = basename(file)
        if not name:
            return False
        found, certain = self._paths_named(name)
        own = _real(os.path.join(self.root, file))
        return not certain or any(path != own for path in found)

    def _paths_named(self, name):
        if name not in self._named:
            self._named[name] = self._scan(name)
        return self._named[name]

    def _scan(self, name):
        """Up to two distinct real files under the workspace whose name is `name`, and whether
        the answer is certain. Distinct, so a file reached twice -- directly and through a
        symlink -- is one file; two of them already answer, so the walk stops there.

        `os.walk` calls its `onerror` for a directory it cannot list and then carries on, so
        without one a subtree the process cannot read would be left out of the answer in
        silence: its homonym would hide, the name would look unique, and the mention would
        inject. The error is taken instead, and the answer stops being certain -- the walk has
        something it did not look at. A root that is absent or unreadable is the same error at
        the first call, so it answers "not certain" too: the tree a mention is made in is the
        premise of every answer it gives."""
        found, seen, failed = [], 0, False

        def unreadable(_error):
            nonlocal failed
            failed = True

        try:
            for dirpath, dirnames, filenames in os.walk(self.root, onerror=unreadable):
                if failed:
                    return found, False
                dirnames[:] = sorted(d for d in dirnames if d not in PRUNED)
                for filename in filenames:
                    if filename.casefold() != name:
                        continue
                    path = _real(os.path.join(dirpath, filename))
                    if path not in found:
                        found.append(path)
                        if len(found) > 1:
                            return found, True
                seen += len(filenames)
                if seen > self.cap:
                    return found, False
        except (OSError, ValueError):
            # The walk gave up on this tree -- a directory it cannot cross, a path it cannot
            # decode -- so the name's answer is "not certain", which `ambiguous` reports as
            # ambiguous: the mention names nothing rather than a guess. Like the swallow in
            # `mentions.py`, this leaves no trace: `errors.log` belongs to the plugin, and no
            # mechanism may import it (`tests/test_plugin_package.py` pins that).
            return found, False
        # A root the walk could not list yields no directory at all, so the loop never ran: the
        # error is the last word on this name, not the answer the empty result would suggest.
        return found, not failed
