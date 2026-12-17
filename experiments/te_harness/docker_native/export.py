"""What one native session leaves behind, read from outside the container, before removal.

Design D4: the export happens **before** the container is removed, and it is what the run is
judged on. Five records of one session, and they are independent on purpose:

======  =================================================================  ==================
record  path (host)                                                       written by
======  =================================================================  ==================
request `<run>/evidence/requests.jsonl`                                   the provider
session `<run>/state/repos/<key>/vibe/sessions/<sid>.json`                 the plugin's hooks
fold    `<run>/state/repos/<key>/vibe/folded.json`                        the detached fold
save    `<run>/state/repos/<key>/vibe/ledger.jsonl`                       the fold's save
export  `<run>/exports/session-<n>/{export.json,session/}`                 the CLI (`--output-dir`)
======  =================================================================  ==================

The plugin's read-time capture (`code_memory_captures/<sid>-<digest>/index.json`) is a sixth,
and it is **ephemeral by design**: `capture.discard` removes it once the fold has taken what
it can ("the fold has taken what it can from them"), so a completed session normally has none
left. What survives is the fold's digest: when a read's proof is in the digest, the plugin read
that file through the native path, and the proof's `sha256` is the bytes the read returned.

Nothing here reads stdout: the session's id comes from the plugin's own record, and every
number comes from a file the plugin or the CLI wrote.
"""
import hashlib
import json
import os
import shutil

from .pins import NativeRefusal

NATIVE_EXPORT = "native-export.json"


def _json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return json.load(stream)
    except (OSError, ValueError):
        return None


def _lines(path):
    try:
        with open(path, encoding="utf-8") as stream:
            return [json.loads(line) for line in stream if line.strip()]
    except (OSError, ValueError):
        return []


def repo_state(pins, run_dir, state=None):
    """The plugin's state for the one repository this run has: `<state>/repos/<key>/vibe`.

    `state` is the `TOKENECONOMIZER_HOME` the session was given. A lone run keeps it inside
    its own directory (`<run>/state`, the default); a Series (#141, design D3) hands in the
    one home its containers share, so every reader here follows that home rather than
    recomputing it.
    """
    root = os.path.join(state or os.path.join(run_dir, "state"), "repos")
    try:
        keys = sorted(k for k in os.listdir(root) if os.path.isdir(os.path.join(root, k)))
    except OSError:
        return None
    return os.path.join(root, keys[0], "vibe") if keys else None


def session_ids(pins, run_dir, state=None):
    """The session ids the plugin recorded, oldest first."""
    home = repo_state(pins, run_dir, state)
    if not home:
        return []
    sessions = os.path.join(home, "sessions")
    try:
        names = sorted(n for n in os.listdir(sessions) if n.endswith(".json"))
    except OSError:
        return []
    out = []
    for name in names:
        record = _json(os.path.join(sessions, name)) or {}
        out.append((float(record.get("started") or 0), name[:-5], record))
    return [(sid, record) for _, sid, record in sorted(out)]


def session_record(pins, run_dir, session_id, state=None):
    home = repo_state(pins, run_dir, state)
    if not home:
        return None
    return _json(os.path.join(home, "sessions", f"{session_id}.json"))


def folded(pins, run_dir, state=None):
    home = repo_state(pins, run_dir, state)
    return (_json(os.path.join(home, "folded.json")) if home else None) or {}


def session_folded(pins, run_dir, session_id, state=None):
    """The fold's LAST write: the session's own record carrying `folded: true` (#152).

    `plugin/fold.py::fold_locked` appends the ledger row, writes `folded.json`, and only then
    re-reads `sessions/<session_id>.json` and sets that flag on it, before returning and
    releasing the fold lock. A reader that stops at `folded.json` can therefore see the marker
    while the fold still has a write to make -- and remove the container inside that window.

    So the marker is not the end of the fold; this flag is. It is read from the record the
    session id names, so another session's flag never answers for this one, and `True` only when
    the value is literally `true`: an absent flag is absent, never a guess.
    """
    record = session_record(pins, run_dir, session_id, state)
    return isinstance(record, dict) and record.get("folded") is True


def ledger_rows(pins, run_dir, state=None):
    home = repo_state(pins, run_dir, state)
    return [r for r in _lines(os.path.join(home, "ledger.jsonl")) if isinstance(r, dict)] \
        if home else []


def session_row(pins, run_dir, session_id, state=None):
    """The save of one session: its ledger row, when the fold has written one."""
    for row in ledger_rows(pins, run_dir, state):
        if row.get("kind") == "session" and row.get("session_id") == session_id:
            return row
    return None


def used_tokens(row):
    """The usage a row states, or 0: an absent field is absent, never a guess."""
    if not isinstance(row, dict):
        return 0
    try:
        return int(row.get("input_tokens") or 0) + int(row.get("output_tokens") or 0)
    except (TypeError, ValueError):
        return 0


def code_memory_fold(row):
    """Code Memory's own fold outcome for one session, from the save row it wrote (#152).

    The fold does not stop when Code Memory cannot: `plugin/fold.py::fold_locked` catches the
    Code Memory step's exception and records `{"error": "code_memory fold failed"}` on the row,
    and `code_memory/fold.py::SharedProposer` records `counts.code_memory.error` when its own
    save failed. Both are internal failures, and both are recorded on a row whose session is
    folded anyway -- so a folded session is not, by itself, a Code Memory that learned.

    A session that legitimately proposed and admitted **nothing** is not a failure: its row
    states `{"error": None}` with its counts. And a row that carries no `code_memory` key at
    all -- the baseline arm, and an install with Code Memory off -- returns None, so the
    baseline's record gains no Code Memory claim: the product leaves the key off, and this
    reader does the same rather than writing a null placeholder.
    """
    if not isinstance(row, dict):
        return None
    code_memory = row.get("code_memory")
    if code_memory is None:
        return None
    if not isinstance(code_memory, dict):
        return {"error": f"not a record: {code_memory!r}"[:200], "proposed": None,
                "admitted": None}
    counts = (((row.get("injection") or {}).get("shared_proposals") or {})
              .get("code_memory") or {})
    counts = counts if isinstance(counts, dict) else {}
    errors = [str(value) for value in (code_memory.get("error"), counts.get("error")) if value]
    return {"error": "; ".join(errors) or None,
            "proposed": counts.get("proposed"),
            "admitted": counts.get("admitted")}


def read_observations(pins, run_dir, state=None):
    """Every read the native path observed, from the fold's own digest.

    A unit is `{path, proof: {path, sha256}, content}`: the plugin proved the file at read
    time and the fold matched it to the session's journal. That proof is the read observation;
    the capture that made it is discarded by the same fold.
    """
    home = repo_state(pins, run_dir, state)
    if not home:
        return []
    mechanisms = os.path.join(home, "mechanisms")
    out = []
    try:
        names = sorted(os.listdir(mechanisms))
    except OSError:
        return []
    for name in names:
        if not name.startswith("code_memory_state"):
            continue
        directory = os.path.join(mechanisms, name)
        for entry in sorted(os.listdir(directory)):
            if not entry.endswith(".json"):
                continue
            state_doc = _json(os.path.join(directory, entry)) or {}
            for session in (state_doc.get("digest") or {}).get("sessions") or []:
                for unit in session.get("units") or []:
                    if isinstance(unit, dict) and isinstance(unit.get("proof"), dict):
                        out.append({"session": session.get("session"), "path": unit.get("path"),
                                    "sha256": unit["proof"].get("sha256"),
                                    "content_sha256": hashlib.sha256(
                                        str(unit.get("content") or "").encode("utf-8")).hexdigest()})
    return out


def captures(pins, run_dir, state=None):
    """The read-time captures still on disk (normally none: the fold consumed them)."""
    home = repo_state(pins, run_dir, state)
    root = os.path.join(home, "code_memory_captures") if home else ""
    if not root or not os.path.isdir(root):
        return []
    found = []
    for entry in sorted(os.listdir(root)):
        index = _json(os.path.join(root, entry, "index.json")) or {}
        found.append({"directory": entry, "captures": len(index.get("captures") or [])})
    return found


def native_trace_path(pins, run_dir, session_id, state=None, vibe=None):
    """Where the CLI wrote this session's unified journal, as the plugin recorded it."""
    record = session_record(pins, run_dir, session_id, state) or {}
    path = record.get("transcript") or ""
    if not path:
        return ""
    if path.startswith(pins.vibe_home):
        return os.path.join(vibe or os.path.join(run_dir, "vibe"),
                            path[len(pins.vibe_home):].lstrip("/"))
    return path


def require_native_trace(pins, run_dir, session_id, state=None, vibe=None):
    """A native journal for this session, or a refusal (design D5).

    Ticket #140: the trace must be verifiable without rebuilding the session from stdout. A
    missing journal means the plugin's own record names a directory that is not there, which
    is the failure mode that otherwise reports success having folded nothing.
    """
    path = native_trace_path(pins, run_dir, session_id, state, vibe)
    if not path or not os.path.isdir(path):
        raise NativeRefusal(f"no native trace: session {session_id} has no unified journal "
                            f"({path or 'no transcript recorded'})", code="no-native-trace")
    for name in ("meta.json", "CURRENT"):
        if not os.path.isfile(os.path.join(path, name)):
            raise NativeRefusal(f"no native trace: {os.path.join(path, name)} is absent",
                                code="no-native-trace")
    return path


def export_dirs(run_dir):
    """The CLI's own export directories, oldest first."""
    root = os.path.join(run_dir, "exports")
    try:
        names = sorted(n for n in os.listdir(root) if n.startswith("session-"))
    except OSError:
        return []
    return [os.path.join(root, n) for n in names]


class Export:
    """Everything one run attested, and the file that states it."""

    def __init__(self, pins, run_dir, session_id, state=None, vibe=None, cli_version=None):
        self.pins = pins
        self.run_dir = os.path.abspath(run_dir)
        self.session_id = session_id
        self.cli_version = cli_version
        self.fingerprint = pins.fingerprint()
        # The homes this session ran with: its own directory's, or the Series' it shares
        # (#141, design D3). The CLI's export stays the session's own.
        self.state = state
        self.vibe = vibe

    @property
    def evidence(self):
        return os.path.join(self.run_dir, "evidence", "requests.jsonl")

    def requests(self):
        from .provider import read_requests
        return read_requests(self.evidence)

    def as_dict(self):
        record = session_record(self.pins, self.run_dir, self.session_id, self.state) or {}
        row = session_row(self.pins, self.run_dir, self.session_id, self.state)
        export_json = self.export_json()
        document = {
            "ticket": 140,
            "pins": self.pins.as_dict(),
            "pins_fingerprint": self.fingerprint,
            "session_id": self.session_id,
            "repo": {"label": (record.get("label") or record.get("repo") or ""),
                     "key": (record.get("key") or ""), "root": record.get("root") or "",
                     "identity": record.get("how") or ""},
            "requests": len(self.requests()),
            "session": {k: record.get(k) for k in ("started", "ended", "end_reason", "source",
                                                   "cwd", "vibe_home", "transcript")},
            "fold": {"folded": self.session_id in folded(self.pins, self.run_dir, self.state),
                     "entry": folded(self.pins, self.run_dir, self.state).get(
                         self.session_id),
                     # The write the marker precedes: what the gate's fourth arrival reads, so
                     # a reader of this attestation can check the same proof (#152).
                     "session_folded": session_folded(self.pins, self.run_dir, self.session_id,
                                                      self.state)},
            "save": row,
            "usage": {"input_tokens": (row or {}).get("input_tokens"),
                      "output_tokens": (row or {}).get("output_tokens"),
                      "usage_status": (row or {}).get("usage_status"),
                      "tokens": used_tokens(row)},
            "reads": read_observations(self.pins, self.run_dir, self.state),
            "captures": captures(self.pins, self.run_dir, self.state),
            "export": {"dir": self.export_dir(),
                       "export_json": export_json,
                       "session_dir": self.session_dir()},
            "config": (export_json or {}).get("config") or {},
            "plugin_config": getattr(self, "plugin_config", None) or {},
        }
        if self.cli_version:
            document["cli"] = {"channel": self.pins.vibe_channel, "version": self.cli_version}
        # Code Memory's own fold outcome, added only when the row states one: a baseline row
        # carries no Code Memory at all, and this attestation then says nothing about it (#152).
        outcome = code_memory_fold(row)
        if outcome is not None:
            document["code_memory_fold"] = outcome
        return document

    def export_dir(self):
        """`<exports>/session-<n>`: the directory the CLI wrote its export into."""
        for directory in reversed(export_dirs(self.run_dir)):
            if os.path.isfile(os.path.join(directory, "export.json")):
                return directory
        return ""

    def session_dir(self):
        """`<exports>/session-<n>/session`: the CLI's copy of the session journal."""
        for directory in reversed(export_dirs(self.run_dir)):
            if os.path.isdir(os.path.join(directory, "session")):
                return os.path.join(directory, "session")
        return ""

    def export_json(self):
        for directory in reversed(export_dirs(self.run_dir)):
            document = _json(os.path.join(directory, "export.json"))
            if document and document.get("session_id") in (None, self.session_id):
                return document
        return None

    def write(self):
        """Write `<run>/native-export.json` -- the attestation the run is reported from."""
        document = self.as_dict()
        with open(os.path.join(self.run_dir, NATIVE_EXPORT), "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2, sort_keys=True)
            stream.write("\n")
        return document


def cleanup(run_dir, keep=False):
    """Remove a run directory, giving the plugin's read-only package copies back first.

    The CLI packages each plugin into `$VIBE_HOME/logs/session/plugins/packages/<hash>/` with
    mode `r-x`, so a plain `rmtree` fails on them; making them writable first is the whole
    difference between a clean run and a directory nobody can delete.
    """
    if keep or not os.path.isdir(run_dir):
        return
    for base, dirs, files in os.walk(run_dir):
        for name in dirs:
            path = os.path.join(base, name)
            try:
                os.chmod(path, 0o755)
            except OSError:
                pass
        for name in files:
            try:
                os.chmod(os.path.join(base, name), 0o644)
            except OSError:
                pass
    shutil.rmtree(run_dir, ignore_errors=True)
