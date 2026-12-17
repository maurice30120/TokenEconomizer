"""A blank slate for one agent's learning state, across every repository it knows.

Spec #121 kept Vibe's learned state per logical repository and per agent under
`$TOKENECONOMIZER_HOME`; #237 asks for one deliberate command that erases it, so that the next
Vibe session starts from nothing. This module is that command's whole scope: what counts as
learned state, what is only a record, and when to refuse.

The command is agent-generic, and so is the `hosts/<agent>/config.json` layer beside it:
`te --host claude reset-learning` erases Claude Code's learning with these same lists, and the
host file is a precedence layer for every host -- inert while absent, which is why nothing moves
for an agent that has never had one. #237 permitted a Vibe-only *activation*, and that is the
only Vibe-specific part: it names `vibe`. Nothing here assumes whose learning it is.

Two lists decide everything, and both are pinned by a test and repeated in the run book
(`plugin/vibe/README.md`):

`REMOVES` -- the state the plugin learns from and injects out of. Deleting the stock alone would
not be a blank slate: `injection.json` holds the rendered Micro-skills block the hook injects
until the next fold, and `sessions/` is what a fold re-reads, so an old session would be folded
again and its facts would come back.

`KEEPS` -- everything else that shares those directories. What a person configured (the settings
files), the identity of the repository, the append-only records of what happened, and the other
mechanisms' state. Two of them decide whether an agent's earlier sessions can be read again: the
history import runs only into a store with nothing folded, and "nothing folded" means no entry in
`folded.json` AND no `kind:"session"` record in `ledger.jsonl`. Both are kept, so the ledger is
what actually holds that gate closed after a reset; deleting `history.json` alone does not re-arm
the import.

One file is therefore written rather than removed: a store under that agent with no
`history.json` gets the `skipped` marker `_mark_history_skipped` writes, the record the import
writes for itself. The rule is one sentence -- no `history.json`, write one -- because the reset
cannot tell a store it has just emptied from one an earlier version emptied, and a store left
with neither the record nor a session record in its ledger is the one that reads as never
imported. That makes the marker a work item in its own right: `plan()` reports a store that
still owes it even when nothing is left to delete, so a rerun after a failed marker write
finishes the job instead of reporting a blank store.

Nothing here is a version manager, an archive or a rollback: the files are deleted, once, under
the plugin's own locks. Every refusal is decided before the first file goes, so a refusal deletes
nothing; a run that fails *while* deleting is not rolled back and can leave a repository half
empty, which it says out loud. The command is idempotent, so running it again finishes what an
interrupted one started.
"""
import contextlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field

from . import fold, history, repos
from .paths import HOME_ENV, home_dir, state_root
from .store import Store, lock_held


@dataclass(frozen=True)
class Item:
    """One state type, named as the plugin stores it, and the decision taken about it."""

    what: str
    why: str


# Learned state, per repository and per agent: removed.
REMOVES = (
    Item("sessions/", "the per-session records a fold reads; kept, every old session would be "
                      "folded again and its facts learned back"),
    Item("folded.json", "the register of sessions already folded, which stands for what is left "
                        "of them"),
    Item("injection.json", "the cached rendered Micro-skills block, which the hook injects until "
                           "the next fold"),
    Item("mechanisms/envfacts_state/", "the Facts `envfacts` learned from those sessions"),
    Item("mechanisms/manual_state/", "the proposer's Facts, its window of session digests and its "
                                     "`forgotten` list"),
    Item("mechanisms/code_memory_state/", "the Code Memory stock of the logical repository"),
    Item("mechanisms/code_memory_captures/", "the read-time captures of sessions still open"),
)

# Everything else under the same roof: left alone.
KEEPS = (
    Item("repos/<key>/config.json", "the settings, which stay as they are -- this command removes "
                                    "what was learned, not how the plugin is configured"),
    Item("repos/<key>/repo.json", "the repository's identity, which `te repos` reads"),
    Item("untool.json", "tool-pruning evidence: another mechanism, and not a memory"),
    Item("untool_applied.json", "what tool pruning wrote into a checkout's settings, which "
                                "`te toolprune restore` needs to take back"),
    Item("envelope.json", "the loop guard's learned turn envelope: never injected as a memory"),
    Item("history.json", "the history import's own record; with the ledger's session records it "
                         "keeps an earlier history from being read again. Written here for every "
                         "store that has none (see `_needs_history_marker`)"),
    Item("ledger.jsonl", "the append-only record of what each session cost, and the other half of "
                         "the import gate: its `kind:\"session\"` records are what make a store "
                         "look already imported. Never injected"),
    Item("events.jsonl", "the audit trail of injections and notices"),
    Item("notices.json", "which notice was already shown"),
    Item("sidecalls.json", "the proposer's per-repository bookkeeping"),
    Item("history.log", "detached-job output (with fold.log, judge.log, repomap.log)"),
    Item("mechanisms/interface_state/", "Codex's capability-package evidence: another agent's "
                                        "mechanism"),
    Item("mechanisms/knowledge_state/", "the retired pre-#189 layout, which nothing reads and "
                                        "nothing injects"),
    Item("sessions/<agent>/", "under the state root: the session-to-repository pins"),
    Item("hosts/<agent>/", "under the state root: the tool catalog and the model-calls marker"),
    Item("~/.vibe", "Vibe's own home: raw session history, the logs and the plugin itself"),
)

# The locks a writer holds while it writes this state: the fold and the proposer (`.fold.lock`),
# a live hook's Code Memory injection or `te code-memory forget` (`.mechanisms.lock`), and the
# store's default (`.state.lock`). Taking them is the only way to know: the files are created and
# never unlinked, so their presence says nothing.
LOCKS = ("fold", "mechanisms", "state")

# What the command returns, and what the `--fresh-vibe` preset reads to tell its three outcomes
# apart: `DONE` nothing left, `STOPPED` part-way and a rerun finishes it, `REFUSED` nothing was
# changed and therefore nothing needs finishing.
DONE, STOPPED, REFUSED = 0, 1, 2


@dataclass(frozen=True)
class Repository:
    """One logical repository's state for this agent, and the paths that would go."""

    key: str
    label: str
    store: str
    targets: tuple
    checkouts: tuple = ()


@dataclass
class Plan:
    """What a blank slate would do, and why it must not."""

    root: str
    host: str
    repositories: list = field(default_factory=list)
    refusals: list = field(default_factory=list)

    @property
    def items(self):
        return sum(len(repo.targets) for repo in self.repositories)


def _plural(count, one, many):
    return f"{count} {one if count == 1 else many}"


def _escapes(root, path):
    """Is `path` outside `root` once symlinks are resolved?

    A state directory can be a symlink (an earlier version wrote one, a person can make one):
    following it would delete files this command was never pointed at."""
    real_root = os.path.realpath(root)
    real = os.path.realpath(path)
    return real != real_root and not real.startswith(real_root + os.sep)


def _checkouts(root, key):
    """The checkouts `index.json` has seen for this key: the clones and worktrees that share it."""
    index = Store(root).read(repos.INDEX) or {}
    return tuple(sorted(path for path, value in (index.get("checkouts") or {}).items()
                        if isinstance(value, dict) and value.get("key") == key))


def plan(root=None, host="vibe", env=None):
    """What a blank slate for `host` would remove, and every reason not to run one."""
    env = os.environ if env is None else env
    root = state_root(env) if root is None else root
    found = Plan(root=root, host=host)
    real_root = os.path.realpath(root)
    if not os.path.exists(root):
        # Not an empty store: no store at all. #237 asks for an error here rather than a
        # deletion on the strength of a path that establishes nothing -- a mistyped
        # `TOKENECONOMIZER_HOME` is the usual way to arrive.
        found.refusals.append(f"there is no state directory at {root}, so the scope this command "
                              f"would delete in cannot be established (is {HOME_ENV} right?)")
        return found
    if not os.path.isdir(root):
        found.refusals.append(f"the state root {root} is not a directory")
        return found
    if real_root in (os.sep, os.path.realpath(home_dir(env))):
        found.refusals.append(f"the state root is {real_root} itself, which is not a "
                              "TokenEconomizer state directory; refusing to work there")
        return found
    every = os.path.join(root, "repos")
    if not os.path.exists(every):
        found.refusals.append(f"{every} does not exist, so no repository has ever been recorded "
                              f"under {root} and the scope cannot be established (a store with "
                              f"nothing learned yet has an empty `repos/`, not none)")
        return found
    if not os.path.isdir(every):
        found.refusals.append(f"{every} is not a directory, so the scope cannot be established")
        return found
    if _escapes(root, every):
        found.refusals.append(f"{every} leads outside {root}; refusing to follow it")
        return found
    try:
        keys = sorted(os.listdir(every))
    except OSError as e:
        # Unreadable is not empty: nothing here can be shown to be this agent's.
        found.refusals.append(f"{every} cannot be read ({e.strerror or e}), so the scope cannot "
                              f"be established")
        return found
    for key in keys:
        repo_dir = os.path.join(every, key)
        if not os.path.isdir(repo_dir):
            continue
        store = os.path.join(repo_dir, host)
        if not os.path.isdir(store):
            continue
        if _escapes(root, store):
            found.refusals.append(f"{store} leads outside {root}; refusing to follow it")
            continue
        targets = []
        for item in REMOVES:
            path = os.path.join(store, item.what.rstrip("/"))
            if os.path.lexists(path):
                if _escapes(root, path):
                    found.refusals.append(f"{path} leads outside {root}; refusing to follow it")
                    break
                targets.append(path)
        else:
            if not targets and not _needs_history_marker(store):
                continue
            label = _label(repo_dir, key)
            found.repositories.append(Repository(key=key, label=label, store=store,
                                                 targets=tuple(targets),
                                                 checkouts=_checkouts(root, key)))
    return found


def _label(repo_dir, key):
    doc = Store(repo_dir).read("repo.json") or {}
    return doc.get("label") or key


def _session_locks(root, host):
    """The per-session hook locks of this agent: `<root>/locks/<agent>/.<session>.lock`."""
    base = os.path.join(root, "locks", host)
    try:
        names = sorted(os.listdir(base))
    except OSError:
        return []
    return [os.path.join(base, name) for name in names if name.endswith(".lock")]


def _import_running(repo, now=None):
    """A history import of this repository that is (or looks) alive."""
    doc = Store(repo.store).read(history.STATE)
    if not isinstance(doc, dict) or doc.get("state") not in fold.HISTORY_BLOCKING:
        return None
    now = time.time() if now is None else now
    beat = doc.get("heartbeat")
    if isinstance(beat, (int, float)) and now - beat >= history.HEARTBEAT_STALE_S:
        return None
    return (f"{repo.label}: an import of earlier sessions is {doc.get('state')} "
            f"(pid {doc.get('pid', '?')}); run it again later, or wait for it")


def _busy(repo, name):
    """Why this repository's `.<name>.lock` being taken means a writer is at work, as a sentence."""
    return (f"{repo.label}: .{name}.lock is held (a fold, the proposer or a live hook is writing)")


def writers(found):
    """Everything that may be writing this state right now, as sentences; none, when none is."""
    busy = []
    for repo in found.repositories:
        for name in LOCKS:
            if lock_held(os.path.join(repo.store, f".{name}.lock")):
                busy.append(_busy(repo, name))
        running = _import_running(repo)
        if running:
            busy.append(running)
    for path in _session_locks(found.root, found.host):
        if lock_held(path):
            busy.append(f"a live session holds {path}")
    return busy


def _say(out, text=""):
    out(text)


def _needs_history_marker(store_path):
    """Does this store owe the import marker: `history.json` absent?

    The marker is a work item in its own right, not a footnote to a deletion. A run can stop
    after its last delete and before the marker lands -- a full disk is enough -- and the store
    is then left with no `folded.json` and no `history.json`, which is exactly the torn store
    `_mark_history_skipped` closes. So `plan()` reports a store that still owes it even when
    nothing is left to delete, and a rerun finishes what the first run started.
    """
    return not os.path.exists(Store(store_path).path(history.STATE))


def _mark_history_skipped(repo):
    """Write the history import's own `skipped` marker into a store that has none.

    `history.json` is kept, because it is the record of what an import did, and it is the first
    thing a session start reads. The gate that actually stops the import re-reading an agent's
    old logs is `folded.json` OR a `kind:"session"` record in `ledger.jsonl`; the ledger is kept
    too. A store written by an earlier version -- or one whose ledger was pruned -- can hold
    folded sessions with neither of those left, and once `folded.json` is gone it looks never
    imported, so `history_import=on` would read the old logs again at the next session start.
    Writing the marker the import writes for itself is the cheap closure: no new state, no new
    machinery. Returns whether it wrote one.
    """
    store = Store(repo.store)
    if os.path.exists(store.path(history.STATE)):
        return False
    store.write(history.STATE, {"state": "skipped", "at": time.time(), "reason":
                                "this agent's learning was reset here, so there is nothing "
                                "folded to read the repository's earlier sessions before"})
    return True


def _describe(found, out):
    """Every path that would go, spelled out: this is the half of the command a person checks."""
    _say(out, f"te reset-learning: {found.host}, every repository under {found.root}")
    if not found.repositories:
        _say(out, "  nothing to remove: no repository has a %s state directory yet" % found.host)
    for repo in found.repositories:
        _say(out, f"  repository  {repo.label}  [{repo.key}]")
        _say(out, f"    store      {repo.store}")
        if repo.checkouts:
            _say(out, f"    checkouts  {', '.join(repo.checkouts)}")
            _say(out, "    (clones and worktrees of one repository share one stock: removed once)")
        for path in repo.targets:
            _say(out, f"    delete     {path}")
        if _needs_history_marker(repo.store):
            _say(out, "    write      history.json, `skipped`: the import's own record, so an "
                      "earlier history is not read back into this store")
    _say(out, "  keeping, deliberately:")
    for item in KEEPS:
        _say(out, f"    {item.what:<28} {item.why}")


def _refuse(found, reasons, out):
    _say(out, f"te reset-learning: refusing to change anything under {found.root}")
    for reason in reasons:
        _say(out, f"  {reason}")
    _say(out, "  nothing was deleted.")
    return REFUSED


def _unusable(error, out):
    """A store this run could not even lock or read: a refusal, decided before anything changed.

    Nothing was deleted, so there is nothing to finish and a rerun is a first run rather than a
    repair -- which is why this is not `_interrupted`. A store directory another process or a
    permission has made unwritable is how a person gets here.
    """
    where = getattr(error, "filename", None) or "the state directory"
    _say(out, "te reset-learning: refusing to change anything")
    _say(out, f"  {where}: {error.strerror or error}")
    _say(out, "  nothing was deleted: a store this command cannot lock or read is one it will "
              "not work in. Nothing is left half-done, so there is nothing to finish -- fix what "
              "is named above and run it again.")
    return REFUSED


def _remove(path):
    """Delete one target: a directory tree, or the file or link itself."""
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def _interrupted(error, out):
    """Say what a stopped deletion left behind, and that running it again finishes it.

    There is no rollback and there is not meant to be (#237: no new machinery): the files are
    deleted, once. What the command owes a person whose run stopped -- a full disk, a permission
    that changed under it -- is a sentence rather than a traceback, and the truth that it is
    idempotent: a rerun deletes what is left and finds nothing left of what this one removed.
    """
    where = getattr(error, "filename", None) or "the state directory"
    _say(out, "te reset-learning: interrupted")
    _say(out, f"  {where}: {error.strerror or error}")
    _say(out, "  nothing is rolled back: what was already deleted stays deleted, and the "
              "repositories it had not reached are untouched. The command is idempotent, so "
              "running it again finishes what is left.")
    return STOPPED


def _hold_writers(found, held):
    """Take every writer's lock for the whole deletion, and say who is at work. An `OSError`
    means a store could not be locked or read at all: nothing has been deleted."""
    busy = []
    for repo in found.repositories:
        for name in LOCKS:
            if not held.enter_context(Store(repo.store).locked(name, timeout=0)):
                busy.append(_busy(repo, name))
        running = _import_running(repo)
        if running:
            busy.append(running)
    for path in _session_locks(found.root, found.host):
        if lock_held(path):
            busy.append(f"a live session holds {path}")
    return busy


def _clear(found, out):
    """Take every writer's lock, describe what goes, then delete it.

    Two phases, and they fail differently: a store that cannot be locked or read is a pre-flight
    refusal, so nothing was deleted and nothing needs finishing, while a failure inside the
    deletions is an interruption that the command's idempotency answers.
    """
    # The locks are taken before the first file goes, so a fold or a live hook that starts
    # meanwhile waits instead of writing into a directory that is being emptied.
    with contextlib.ExitStack() as held:
        try:
            busy = _hold_writers(found, held)
        except OSError as e:
            return _unusable(e, out)
        _describe(found, out)
        if busy:
            return _refuse(found, busy, out)
        marked = 0
        try:
            for repo in found.repositories:
                for path in repo.targets:
                    _remove(path)
                if _mark_history_skipped(repo):
                    marked += 1
        except OSError as e:
            return _interrupted(e, out)
        if found.items:
            _say(out, f"  {_plural(found.items, 'item', 'items')} in "
                      f"{_plural(len(found.repositories), 'repository', 'repositories')} deleted; "
                      f"the other agents and every checkout are untouched")
        else:
            _say(out, f"  nothing left to delete in "
                      f"{_plural(len(found.repositories), 'repository', 'repositories')}; only "
                      f"the import record was missing")
        if marked:
            _say(out, f"  wrote the `skipped` import record in {_plural(marked, 'store', 'stores')}; "
                      f"earlier sessions are not read back")
    left = plan(root=found.root, host=found.host)
    if left.items or left.refusals:
        _say(out, "te reset-learning: something rewrote this state while it was being removed:")
        for repo in left.repositories:
            for path in repo.targets:
                _say(out, f"  {path}")
            if not repo.targets:
                _say(out, f"  {repo.label}: its `skipped` import record is missing again")
        for reason in left.refusals:
            _say(out, f"  {reason}")
        return STOPPED
    return DONE


def run(found, out=print, dry_run=False):
    """Remove what `found` lists, or refuse. Returns the process's exit code."""
    if found.refusals:
        return _refuse(found, found.refusals, out)
    if not found.repositories:
        _describe(found, out)
        _say(out, "  nothing to do.")
        return DONE
    if dry_run:
        busy = writers(found)
        _describe(found, out)
        if busy:
            return _refuse(found, busy + ["(dry run: nothing was changed)"], out)
        if found.items:
            _say(out, f"  {_plural(found.items, 'item', 'items')} in "
                      f"{_plural(len(found.repositories), 'repository', 'repositories')}, for the "
                      f"{found.host} agent only")
        _say(out, "  dry run: nothing was changed")
        return DONE
    try:
        return _clear(found, out)
    except OSError as e:
        # Nothing else may trace: a failure the two phases did not name -- planning the store
        # again afterwards, say -- is still an interruption, and still not a stack trace.
        return _interrupted(e, out)


def main(host, dry_run=False, root=None, env=None, out=print):
    """The command: plan, then run or preview. No question is asked, and none is answered."""
    found = plan(root=root, host=host, env=env)
    return run(found, out=out, dry_run=dry_run)
