#!/usr/bin/env python3
"""The Rex observer: a readable, text-only view of Code Memory creations and injections.

Everything Rex touches lives under `integrations/rex/` (#238), and the dependency runs one way:
this module may read the package's state through its public paths
(`tokeneconomizer.plugin.paths`, `tokeneconomizer.code_memory.paths`), so it reads the stock the
plugin writes rather than a second copy of the layout -- and nothing under `tokeneconomizer/`
imports this, mentions it or knows it exists. Delete the directory and TokenEconomizer is
exactly what it was; nothing in the package has to change.

What it watches, and what it refuses to claim
---------------------------------------------
Two sources, both read-only, both belonging to ONE explicitly chosen logical repository and the
`vibe` host (`TOKENECONOMIZER_HOME/repos/<identity>/vibe`):

  `mechanisms/code_memory_state/<key>.json`   the Code Memory stock `te` rewrites when it folds a
                                             session. New id = a creation, a known id whose
                                             contract changed = an update. The first read is a
                                             BASELINE: what is already stored is reported as
                                             existing, never as created that moment.
  `events.jsonl`                             what `LiveController._log` appends. A `code_memory`
                                             event says an entry was SELECTED for injection after a
                                             tool call -- and the core writes it BEFORE
                                             `host.context(...)`, so it proves no display. The
                                             line says so; the label is "INJECTION" only because
                                             that is the mechanism's name for it.

The stock is read as stable snapshots: it is written through a temporary file and `os.replace`, so
a reader sees the document before or after a fold, never half of it. An absent, truncated or
invalid document is tolerated and reported as such, and the previous snapshot stays the reference
until a readable one arrives. `events.jsonl` is followed by byte offset, so a rotation or a
truncation is noticed and re-read rather than silently missed, and an event already reported in
this run is never reported twice.

Standard library only, no network, no daemon, no pane unless `te-rex open` is asked for.
"""
import argparse
import hashlib
import json
import os
import signal
import subprocess
import sys
import time

HOST = "vibe"
# The labels a person reads. Everything after them is `key=value`, so the pane stays greppable and
# a kind is never guessed from prose.
KINDS = ("CREATED", "UPDATED", "RETIRED", "INJECTION", "NOTICE")
_KIND_WIDTH = max(len(kind) for kind in KINDS)
# Events already reported in this run, by the key of one `code_memory` event, so a re-read after a
# truncation cannot print it twice. Bounded, so a long day does not grow without limit.
_SEEN_CAP = 4096
# A claim is the person's own text in their own terminal; it is cut so one line stays one line.
_CLAIM_CHARS = 60
# The Rex pane the observer runs in, and how it is opened. `--focus=false` is what keeps it out of
# the way; `--autostart=false` is what keeps this tool from ever starting a server by itself.
REX_LABEL = "TokenEconomizer Memories"
REX_SPLIT = ("split", "--focus=false", "--keep-open", "--autostart=false", "--label", REX_LABEL)

_ABSENT, _UNREADABLE, _OK = "absent", "unreadable", "ok"


def stamp(at):
    """`at` (an epoch, as the core writes it) as HH:MM:SS in this machine's own time."""
    try:
        return time.strftime("%H:%M:%S", time.localtime(float(at)))
    except (TypeError, ValueError, OverflowError, OSError):
        return "--:--:--"


def _spell(value):
    """A value as one `key=value` word: whitespace becomes `+`, so a field never splits a line."""
    body = "_".join(str(value).split())
    return body or "-"


def line(kind, at, **fields):
    """One event line: `[HH:MM:SS] KIND     key=value ...`."""
    rendered = " ".join(f"{key}={_spell(value)}" for key, value in fields.items()
                        if value not in (None, ""))
    return f"[{stamp(at)}] {kind:<{_KIND_WIDTH}} {rendered}".rstrip()


def notice(at, message, **fields):
    """One NOTICE line: the same prefix, then free text saying what was tolerated."""
    head = " ".join(f"{key}={_spell(value)}" for key, value in fields.items()
                    if value not in (None, ""))
    return f"[{stamp(at)}] {'NOTICE':<{_KIND_WIDTH}} {head + ' ' if head else ''}{message}"


def _short(text, limit=_CLAIM_CHARS):
    """A value cut to one line's worth, with an ellipsis when it was cut."""
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _joined(values, limit=3):
    """A comma-joined list, capped, with `+N` when more were left out."""
    items = [str(value) for value in values if value]
    return ",".join(items[:limit]) + (f"+{len(items) - limit}" if len(items) > limit else "")


def _proofs(spec):
    proofs = spec.get("proof")
    return [proof for proof in proofs if isinstance(proof, dict)] if isinstance(proofs, list) else []


def entry_fingerprint(spec):
    """What makes a stored entry the contract it is: its spec, never its lifecycle.

    The lifecycle lives beside the spec (`life`) and moves on its own; a fold that only moves an
    entry's state is not a new version of the mechanism the entry explains.
    """
    try:
        blob = json.dumps(spec, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        blob = repr(spec)
    return hashlib.sha256(blob.encode("utf-8", "replace")).hexdigest()


def entry_fields(fid, record):
    """The readable facts about one stored entry: never its hashes, never its stored code."""
    record = record if isinstance(record, dict) else {}
    spec = record.get("spec") if isinstance(record.get("spec"), dict) else {}
    life = record.get("life") if isinstance(record.get("life"), dict) else {}
    files, symbols = [], []
    for proof in _proofs(spec):
        if proof.get("path") and proof["path"] not in files:
            files.append(proof["path"])
        if proof.get("symbol") and proof["symbol"] not in symbols:
            symbols.append(proof["symbol"])
    return dict(id=_spell(fid), rev=_spell(spec.get("rev", 1)),
                state=_spell(life.get("state") or "?"),
                files=_joined(files) if files else None,
                symbols=_joined(symbols) if symbols else None,
                claim=json.dumps(_short(spec.get("claim")), ensure_ascii=False))


class Observer:
    """One watched repository: the Code Memory stock and the events log, read as they change.

    `baseline()` states where it starts, `poll()` reports what changed since the last call, and
    `stop()` ends the loop: both return the lines they produced, in order, and printing them is the
    caller's business (`run_forever` here, a test's own list there).
    """

    def __init__(self, events_path, stock_path, repo_label="", host=HOST, from_start=False):
        self.events_path = events_path
        self.stock_path = stock_path
        self.repo_label = repo_label or "?"
        self.host = host
        self.from_start = from_start
        self._offset = 0              # bytes of events.jsonl already reported
        self._events_identity = None  # (device, inode) of the log that offset belongs to
        self._seen = {}               # event key -> None, in insertion order
        self._known = {}              # fact id -> contract fingerprint
        self._stock_seen = None       # (mtime, size) of the last stock read
        self._stock_note = ""         # the last stock notice, so it is said once
        self._stopped = False

    # ---- plumbing -------------------------------------------------------------------------
    def stop(self):
        self._stopped = True

    @property
    def stopped(self):
        return self._stopped

    def _emit(self, lines, rendered):
        lines.append(rendered)
        return lines

    # ---- the stock ------------------------------------------------------------------------
    def _read_stock(self):
        """(document, status): the stock as it is on disk, or why it could not be read."""
        try:
            with open(self.stock_path, encoding="utf-8") as fh:
                document = json.load(fh)
        except FileNotFoundError:
            return None, _ABSENT
        except (OSError, ValueError):
            return None, _UNREADABLE
        if not isinstance(document, dict):
            return None, _UNREADABLE
        return document, _OK

    @staticmethod
    def _entries(document):
        facts = document.get("facts") if isinstance(document, dict) else None
        return facts if isinstance(facts, dict) else {}

    @staticmethod
    def _fingerprints(entries):
        return {fid: entry_fingerprint(record.get("spec") if isinstance(record, dict) else {})
                for fid, record in entries.items()}

    def _stat(self):
        try:
            st = os.stat(self.stock_path)
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def baseline(self):
        """Start the run: state what is already there, and report none of it as created."""
        lines = []
        self._emit(lines, f"TokenEconomizer Code Memory observer -- repo {self.repo_label} "
                          f"(host {self.host})")
        self._emit(lines, f"  stock   {self.stock_path}")
        self._emit(lines, f"  events  {self.events_path}")
        document, status = self._read_stock()
        entries = self._entries(document)
        self._known = self._fingerprints(entries)
        if status == _ABSENT:
            self._emit(lines, "  baseline  no stock file for this repository yet: the first entry "
                              "`te` writes here will be reported as CREATED")
        elif status == _UNREADABLE:
            self._stock_note = _UNREADABLE
            self._emit(lines, "  baseline  the stock file is not readable JSON right now: nothing "
                              "is counted from it until it is")
        elif not entries:
            self._emit(lines, "  baseline  the stock is empty (nothing has been learned here yet)")
        else:
            self._emit(lines, f"  baseline  {len(entries)} "
                              f"{'entry' if len(entries) == 1 else 'entries'} already in the "
                              "stock; they are reported as existing here, never as CREATED")
        self._stock_seen = self._stat() if status == _OK else None
        self._emit(lines, "  note  INJECTION = an entry `te` SELECTED for injection after a tool "
                          "call. It logs that selection before host.context(), so the line does "
                          "not prove the block was displayed to the model.")
        self._seek_events_end()
        return lines

    def _stock_notice(self, lines, key, message):
        """Say once what is wrong with the stock, not on every poll while it stays wrong."""
        if self._stock_note == key:
            return
        self._stock_note = key
        self._emit(lines, notice(time.time(), message, stock=key))

    def _poll_stock(self, lines):
        current_stat = self._stat()
        if current_stat is not None and current_stat == self._stock_seen:
            return                      # nothing was written since the last read
        self._stock_seen = current_stat
        document, status = self._read_stock()
        if status == _ABSENT:
            self._stock_notice(lines, _ABSENT, "the stock file is gone (removed or cleared); the "
                                               "last snapshot stays the reference")
            return
        if status == _UNREADABLE:
            self._stock_notice(lines, _UNREADABLE, "the stock file is not readable JSON (a write in "
                                                  "progress, a truncated or a hand-edited file); "
                                                  "the last snapshot stays the reference")
            return
        self._stock_note = ""
        entries = self._entries(document)
        current = self._fingerprints(entries)
        at = self._written_at()
        for fid, record in entries.items():
            if fid not in self._known:
                self._emit(lines, line("CREATED", at, **entry_fields(fid, record)))
            elif current.get(fid) != self._known[fid]:
                self._emit(lines, line("UPDATED", at, **entry_fields(fid, record)))
        for fid in [fid for fid in self._known if fid not in current]:
            self._emit(lines, line("RETIRED", at, id=_spell(fid),
                                   why="gone-from-the-stock"))
        self._known = current

    def _written_at(self):
        """The moment the stock was written -- the fold's own time, not the poll's."""
        try:
            return os.stat(self.stock_path).st_mtime
        except OSError:
            return time.time()

    # ---- events.jsonl ---------------------------------------------------------------------
    def _seek_events_end(self):
        """Where the log starts: at its end, unless this run asks for the whole history."""
        try:
            info = os.stat(self.events_path)
        except OSError:
            info = None
        self._events_identity = (info.st_dev, info.st_ino) if info else None
        self._offset = 0 if (self.from_start or info is None) else info.st_size

    def poll(self):
        """Everything that changed since the last call, oldest line first."""
        lines = []
        self._poll_stock(lines)
        self._poll_events(lines)
        return lines

    def _poll_events(self, lines):
        try:
            info = os.stat(self.events_path)
        except OSError:
            return
        if self._rotated(info):
            # Rotation or truncation: re-read from the start, and never repeat what this run
            # already reported.
            self._offset = 0
            self._emit(lines, notice(time.time(), "events.jsonl restarted from its beginning "
                                                  "(rotated or truncated); events already reported "
                                                  "in this run are not repeated",
                                     events="rotated"))
        self._events_identity = (info.st_dev, info.st_ino)
        if info.st_size == self._offset:
            return
        try:
            with open(self.events_path, "rb") as fh:
                fh.seek(self._offset)
                chunk = fh.read()
        except OSError:
            return
        end = chunk.rfind(b"\n")
        if end < 0:
            return                      # a line still being written: wait for its newline
        complete = chunk[:end + 1]
        self._offset += len(complete)
        unreadable = 0
        for raw in complete.split(b"\n"):
            if not raw.strip():
                continue
            try:
                event = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                unreadable += 1
                continue
            self._report_event(lines, event)
        if unreadable:
            self._emit(lines, notice(time.time(), f"{unreadable} line(s) of events.jsonl were not "
                                                   "JSON and were skipped", events="unreadable"))

    def _rotated(self, info):
        """Whether the log this poll reads is a different one than the offset belongs to.

        Three ways a tail can be lost, and the offset has to follow all of them: the file was
        replaced (a new inode, as a log rotation does), it shrank below what was already read (a
        truncation in place), or it was truncated and has already grown past that offset again --
        which the byte before the offset betrays, since a whole line always ends with a newline.
        """
        if self._events_identity and (info.st_dev, info.st_ino) != self._events_identity:
            return True
        if info.st_size < self._offset:
            return True
        if self._offset > 0 and self._byte_before_offset() not in (b"\n", b""):
            return True
        return False

    def _byte_before_offset(self):
        try:
            with open(self.events_path, "rb") as fh:
                fh.seek(self._offset - 1)
                return fh.read(1)
        except OSError:
            return b""

    def _report_event(self, lines, event):
        if not isinstance(event, dict) or event.get("kind") != "code_memory":
            return
        key = (event.get("session_id"), event.get("code_memory_id"), event.get("signal"),
               event.get("trigger"), event.get("at"))
        if key in self._seen:
            return
        self._seen[key] = None
        for old in list(self._seen)[:max(0, len(self._seen) - _SEEN_CAP)]:
            self._seen.pop(old, None)
        shadow = bool(event.get("shadow"))
        self._emit(lines, line("INJECTION", event.get("at"),
                               id=_spell(event.get("code_memory_id", "?")),
                               signal=_spell(event.get("signal", "?")),
                               trigger=_spell(event.get("trigger", "?")),
                               read_before="yes" if event.get("read_before") else "no",
                               tool=_spell(event.get("tool", "-")),
                               session=_spell(str(event.get("session_id") or "-")[:12]),
                               shadow="on-nothing-delivered" if shadow else None))


def resolve_paths(repo_dir, label=""):
    """The two files this repository's `vibe` host keeps: (label, events, stock).

    The identity is the CORE's own (`plugin.paths.repo_identity`), never a second guess here: a
    clone, a linked worktree and a re-clone of one repository share the key, so the observer
    follows the stock wherever the session that learned it ran. Nothing is created: the paths are
    built, not made (`code_memory.paths.stock_path` is pure).
    """
    from tokeneconomizer.code_memory.paths import stock_path
    from tokeneconomizer.plugin.paths import repo_identity, repo_state_dir

    identity = repo_identity(repo_dir)
    store = repo_state_dir(identity, HOST)
    return {"label": label or identity.label,
            "events": os.path.join(store, "events.jsonl"),
            "stock": stock_path(os.path.join(store, "mechanisms"), identity.key)}


def resolve_paths_or_explain(repo_dir, label=""):
    try:
        return resolve_paths(repo_dir, label), ""
    except ImportError as exc:
        return None, (f"te-rex: the TokenEconomizer package is not importable ({exc}).\n"
                      "  Run `te-rex` through the checkout's venv (the installer writes a "
                      "launcher that does), or set PYTHONPATH to the checkout.")


def _print(lines):
    for rendered in lines if isinstance(lines, list) else [lines]:
        print(rendered, flush=True)


def pause(watch, seconds, sleep=time.sleep, step=0.25):
    """Wait `seconds`, in slices, so a stop is felt at once and not after a whole interval."""
    waited = 0.0
    while not watch.stopped and waited < seconds:
        slice_ = min(step, seconds - waited)
        sleep(slice_)
        waited += slice_


def run_forever(watch, interval, sleep=time.sleep):
    """State the baseline, then report each poll until the loop is stopped."""
    print(f"  watching every {interval:g}s (Ctrl-C to stop)", flush=True)
    _print(watch.baseline())
    _print(watch.poll())
    while not watch.stopped:
        pause(watch, interval, sleep)
        if watch.stopped:
            break
        _print(watch.poll())
    print("  stopped", flush=True)
    return 0


def install_signal_handlers(watch):
    """Ctrl-C in the pane, and a polite `kill`, both end the loop instead of the process."""
    def handler(_number, _frame):
        watch.stop()

    for number in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(number, handler)
        except (ValueError, OSError, AttributeError):     # not the main thread, or no signal
            pass


# ---- the commands -------------------------------------------------------------------------

def command_watch(args):
    label = args.label or ""
    if args.stock or args.events:
        if not (args.stock and args.events):
            print("te-rex watch: --stock and --events go together", flush=True)
            return 2
        paths = {"label": label or args.repo, "stock": args.stock, "events": args.events}
    else:
        paths, why = resolve_paths_or_explain(args.repo, label)
        if paths is None:
            print(why, flush=True)
            return 2
    watch = Observer(events_path=paths["events"], stock_path=paths["stock"],
                     repo_label=paths["label"], from_start=args.from_start)
    if args.once:
        _print(watch.baseline())
        _print(watch.poll())
        return 0
    install_signal_handlers(watch)
    return run_forever(watch, args.interval)


def _stock_summary(path):
    """How many entries the stock holds, without creating or changing anything."""
    try:
        with open(path, encoding="utf-8") as fh:
            document = json.load(fh)
    except FileNotFoundError:
        return "no stock for this repository yet (nothing has been learned here)"
    except (OSError, ValueError):
        return "the stock file is not readable JSON right now"
    facts = document.get("facts") if isinstance(document, dict) else None
    facts = facts if isinstance(facts, dict) else {}
    return f"{len(facts)} entries ({', '.join(sorted(facts)) or 'none'})"


def _rex_binary():
    path = os.environ.get("PATH", "")
    for directory in path.split(os.pathsep):
        if not directory:
            continue
        candidate = os.path.join(directory, "rex")
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ""


def _rex_server(interpreter, timeout=15):
    """(running, text) from `rex server status`, asked with `--autostart=false`.

    `--autostart` defaults to TRUE on the Rex CLI, so a probe that forgot this flag would start a
    server. Nothing in this integration starts one: the person does, or it already was running.
    """
    try:
        done = subprocess.run([interpreter, "server", "status", "--autostart=false"],
                              capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"could not ask rex ({exc})"
    if done.returncode == 0:
        return True, "the Rex server is running"
    return False, "the Rex server is not running"


def command_status(args):
    paths, why = resolve_paths_or_explain(args.repo, args.label)
    if paths is None:
        print(why, flush=True)
        return 2
    print(f"repo     {paths['label']}  (host {HOST})", flush=True)
    print(f"stock    {paths['stock']}", flush=True)
    print(f"         {_stock_summary(paths['stock'])}", flush=True)
    print(f"events   {paths['events']}", flush=True)
    rex = _rex_binary()
    print(f"rex      {rex or 'not detected on PATH (Rex is optional)'}", flush=True)
    if rex:
        running, text = _rex_server(rex)
        print(f"         {text}", flush=True)
        if not running:
            print("         start it yourself (`rex server start`), or watch in a terminal:",
                  flush=True)
    print(f"watch    te-rex watch --repo {args.repo}", flush=True)
    print(f"pane     te-rex open  --repo {args.repo}", flush=True)
    return 0


def _observer_argv(repo_dir, label=""):
    """The command the pane runs: this same file, watching the same repository."""
    argv = [sys.executable, os.path.abspath(__file__), "watch", "--repo", repo_dir]
    if label:
        argv.extend(["--label", label])
    return argv


def _split_command(repo_dir, label=""):
    return (["rex", *REX_SPLIT, "--", *_observer_argv(repo_dir, label)])


def command_open(args):
    import shlex

    rex = _rex_binary()
    if not rex and not args.dry_run:
        print("te-rex: Rex is not detected on PATH -- nothing to open (Rex is optional).\n"
              "  The same view runs in any terminal: te-rex watch", flush=True)
        return 1
    argv = _split_command(args.repo, args.label)
    argv[0] = rex or "rex"
    printed = " ".join(shlex.quote(part) for part in argv)
    if args.dry_run:
        print(printed, flush=True)
        print("  (dry run: no pane opened, no server started)", flush=True)
        return 0
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"te-rex: rex could not open a pane ({exc}).\n"
              "  The same view runs in any terminal: te-rex watch", flush=True)
        return 1
    if done.returncode != 0:
        detail = (done.stderr or done.stdout or "").strip()
        print(f"te-rex: rex refused to open the pane (exit {done.returncode}).\n"
              f"  {detail}\n"
              "  A stopped server is the usual reason: start it yourself (`rex server start`).\n"
              "  The same view runs in any terminal: te-rex watch", flush=True)
        return 1
    print(f"Rex: opened a pane labelled {REX_LABEL} (no focus taken).", flush=True)
    print("  Without Rex, the same view runs in any terminal: te-rex watch", flush=True)
    return 0


DEMO_FACTS = {
    "store-read": {"spec": {"id": "store-read",
                            "claim": "Store.read returns the default for a missing document.",
                            "injection": "Store.read returns the default for a missing document.",
                            "rev": 1,
                            "proof": [{"kind": "symbol", "path": "tokeneconomizer/plugin/"
                                                              "store.py",
                                       "symbol": "Store.read", "sha256": "0" * 64}]},
                   "life": {"state": "ACTIVE"}},
    "fold-lock": {"spec": {"id": "fold-lock",
                           "claim": "The fold holds the mechanisms lock for a whole session.",
                           "injection": "The fold holds the mechanisms lock for a whole session.",
                           "rev": 2,
                           "proof": [{"kind": "symbol", "path": "tokeneconomizer/plugin/"
                                                             "fold.py",
                                      "symbol": "fold_session", "sha256": "1" * 64}]},
                  "life": {"state": "ACTIVE"}},
}


def command_demo(args):
    """Write the two little documents a person can watch, and name the command that watches them."""
    where = args.dir
    os.makedirs(where, exist_ok=True)
    stock_path = os.path.join(where, "stock.json")
    events_path = os.path.join(where, "events.jsonl")
    started = time.time() - 90
    with open(stock_path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump({"repo": "demo/repo", "now": 2, "facts": DEMO_FACTS}, fh, indent=2,
                  sort_keys=True)
    events = [dict(kind="code_memory", code_memory_id="store-read", signal="Store.read",
                   trigger="tool", when="after_call", read_before=False, tool="Read",
                   at=started + 30, session_id="demo-session", shadow=False),
              dict(kind="code_memory", code_memory_id="fold-lock", signal="fold_session",
                   trigger="tool", when="after_call", read_before=True, tool="Grep",
                   at=started + 60, session_id="demo-session", shadow=False)]
    with open(events_path, "w", encoding="utf-8", newline="\n") as fh:
        for event in events:
            fh.write(json.dumps(event, sort_keys=True) + "\n")
    print(f"wrote {stock_path}\nwrote {events_path}", flush=True)
    print("watch them with:\n  te-rex watch --stock %s --events %s --from-start"
          % (stock_path, events_path), flush=True)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="te-rex",
        description="Rex observer for TokenEconomizer's Code Memory (optional, peripheral).")
    sub = parser.add_subparsers(dest="command")

    def common(name, help_text):
        one = sub.add_parser(name, help=help_text)
        one.add_argument("--repo", default=os.getcwd(),
                         help="the checkout of the repository to watch (default: here)")
        one.add_argument("--label", default="", help="how to name the repository in the view")
        return one

    watch = common("watch", "the standalone console view (no Rex needed)")
    watch.add_argument("--stock", default="", help="a stock file, instead of the resolved one")
    watch.add_argument("--events", default="", help="an events log, instead of the resolved one")
    watch.add_argument("--from-start", action="store_true",
                       help="replay the log from its beginning instead of its end")
    watch.add_argument("--interval", type=float, default=2.0, help="seconds between polls")
    watch.add_argument("--once", action="store_true", help="one poll, then exit")
    watch.set_defaults(run=command_watch)

    status = common("status", "where the view reads, and whether Rex is there")
    status.set_defaults(run=command_status)

    open_ = common("open", "ask Rex for a pane (no focus, no server started)")
    open_.add_argument("--dry-run", action="store_true", help="print the command, run nothing")
    open_.set_defaults(run=command_open)

    demo = sub.add_parser("demo", help="write a small stock and log to watch")
    demo.add_argument("--dir", default=os.path.join(os.getcwd(), "rex-demo"),
                      help="where to write the two documents")
    demo.set_defaults(run=command_demo)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(sys.argv[1:] if argv is None else list(argv))
    if not getattr(args, "run", None):
        parser.print_help()
        return 0
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
