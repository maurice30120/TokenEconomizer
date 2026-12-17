#!/usr/bin/env python3
"""The Rex observer: a readable, text-only view of Code Memory creations and injections.

Everything Rex touches lives under `integrations/rex/` (#238). This file does the actual work and
nothing in `tokeneconomizer/` imports it, mentions it or knows it exists: delete the directory and
TokenEconomizer is exactly what it was.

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
    `stop()` ends the loop. Both return the lines they produced, in order, and hand each one to
    `out` when one is given -- the console is this MVP's only output.
    """

    def __init__(self, events_path, stock_path, repo_label="", host=HOST, from_start=False,
                 out=None):
        self.events_path = events_path
        self.stock_path = stock_path
        self.repo_label = repo_label or "?"
        self.host = host
        self.from_start = from_start
        self.out = out
        self._offset = 0            # bytes of events.jsonl already reported
        self._events_identity = None  # (device, inode) of the log that offset belongs to
        self._seen = {}             # event key -> None, in insertion order
        self._known = {}            # fact id -> contract fingerprint
        self._stock_seen = None     # (mtime, size) of the last stock read
        self._stock_note = ""       # the last stock notice, so it is said once
        self._stopped = False

    # ---- plumbing -------------------------------------------------------------------------
    def stop(self):
        self._stopped = True

    @property
    def stopped(self):
        return self._stopped

    def _emit(self, lines, rendered):
        lines.append(rendered)
        if self.out is not None:
            self.out(rendered)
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


def main(argv=None):
    return 0


if __name__ == "__main__":
    sys.exit(main())
