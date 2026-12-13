"""The read-time capture of #190, replayed two ways, with no model call.

The ticket's problem was measured at FOLD time, on the 36 real Vibe sessions of the paid #166
replay: the native path A yielded 15 reads and the symbolic path C one declaration, because
#185/#186 matched a result's text against a tree that had since moved. The proof of a read can
only be established at the instant the result is returned, which is what `capture.record` does.
These 36 sessions were recorded WITHOUT that hook, so replaying them through the fold cannot show
the gain -- their captures do not exist, and the lane names that absence (`capture-missing`).

What this script measures instead, in two halves:

`--series SERIES` replays the HOOK over a recorded series: for every attempt directory holding a
`tree` and a Vibe unified session, it rebuilds the `post_tool` payload of each settled tool result
and drives the product's own `capture.record` on the archived tree. It reports how many results it
looked at, how many windows it captured, how many declarations those windows state (distinct by
path and name) and what it refused by name -- then folds the session through the product's lane to
show that those captures are citable. `SERIES` is a `results/<bench>/knowledge-only--development/
<repo>_s<seed>` directory, the shape `replay_vibe_digest.py` reads.

  THE LIMIT THAT DECIDES THIS FIGURE: the archived tree is the END state of the attempt, not the
  file as it stood when each result was returned. A window whose text the final tree no longer
  holds locates nowhere here and is refused `text-not-in-file`, though it may well have located at
  the instant it was shown. So the counts below are an INDICATION of what the hook would have
  captured in a real session -- a lower bound on the windows and an over-count of that refusal --
  and never a production result. Nothing here says how much Knowledge a model would have written
  from it, and no saving is claimed.

`--checkout ROOT` takes the other half: one capture whose inputs are real, produced the way a
session produces it. It picks a declaration of a file of ROOT as it stands, prints those lines the
way a shell result would carry them (the Vibe `post_tool` payload shape recorded in
`tests/fixtures/vibe/post_tool.json`), drives `capture.record`, writes the unified session the fold
reads (`tests/fixtures/vibe-unified`'s chunk shape), folds it in the C representation with a
hand-written candidate standing in for the proposer, and reports the capture, the unit, the
admission and the delivery. No model, no network.

Usage:
    python experiments/scripts/replay_readtime_captures.py --series CORPUS/results-fix/knowledge-only--development/django_s0 --out /tmp/readtime-190
    python experiments/scripts/replay_readtime_captures.py --checkout . --out /tmp/readtime-190
"""
import argparse
import glob
import json
import os
import sys
import tempfile
from collections import Counter
from types import SimpleNamespace

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from tokeneconomizer.knowledge import capture                                # noqa: E402
from tokeneconomizer.knowledge.digest import session_unit                    # noqa: E402
from tokeneconomizer.knowledge.observation import reads, records             # noqa: E402
from tokeneconomizer.knowledge.proof import declarations_of, outermost        # noqa: E402
from tokeneconomizer.knowledge.provenance import Scope                       # noqa: E402
from tokeneconomizer.knowledge.stage import Knowledge                        # noqa: E402
from tokeneconomizer.plugin.hosts import Vibe                                # noqa: E402
from tokeneconomizer.plugin.store import Store                               # noqa: E402
from tokeneconomizer.trace import vibe as vibe_trace                         # noqa: E402

SOURCES = (".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".c", ".h", ".cpp")


# ---- the hook, replayed over a recorded series ------------------------------------------------

def attempts(series):
    """Every attempt directory of one recorded series that holds a tree to prove against."""
    found = [path for path in sorted(glob.glob(os.path.join(series, "2026*__*")))
             if os.path.isdir(os.path.join(path, "tree"))]
    return found


def unified_sessions(attempt):
    """The Vibe sessions one attempt recorded, in path order."""
    return sorted(glob.glob(os.path.join(attempt, "vibe-home", "logs", "session", "unified", "*")))


def post_tool(effect, sid):
    """The `post_tool` payload Vibe's hook receives for one settled tool effect, as the fixture
    `tests/fixtures/vibe/post_tool.json` records it: the tool's own structured result, the call's
    arguments, the host's success flag and the call id, prepared by the host's own `prepare`."""
    native = {"hook_event_name": "post_tool", "session_id": sid,
              "tool_name": effect["name"], "tool_call_id": effect["tool_call_id"],
              "tool_input": effect["input"],
              "tool_status": "success" if effect["status"] == "completed" else "failed",
              "tool_output": effect["structured"]}
    return Vibe().prepare(native, {})


def _aliased(value, alias, tree):
    """`value` with the container's checkout spelled as the archived tree, strings only.

    A recorded command names the directory the harness mounted, not the directory the archive
    holds: the two are the same checkout, so a replay that does not say so refuses every absolute
    hint the session made. Only the CALL is rewritten -- never the result's text, whose fingerprint
    is what ties a capture to its transcript -- and the report says which alias was applied.
    """
    if not alias:
        return value
    if isinstance(value, str):
        return value.replace(alias, tree)
    if isinstance(value, dict):
        return {key: _aliased(item, alias, tree) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_aliased(item, alias, tree) for item in value]
    return value


def replay_hook(session, tree, workdir, sid="replay", alias=None):
    """The Product's read-time capture, driven over one session's results against `tree`.

    The store is a temporary one: this replay writes nothing a fold would later see, and each
    session is captured alone so a directory cannot leak into another.
    """
    store = Store(os.path.join(workdir, "captures"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=tree))
    effects = [effect for effect in vibe_trace.tool_effects(session)
               if isinstance(effect.get("structured"), dict)]
    for effect in effects:
        capture.record(store, sid, ctx, post_tool(dict(effect, input=_aliased(effect.get("input"),
                                                                             alias, tree)), sid),
                       scope=Scope(tree), host="vibe")
    directory = capture.session_dir(store, sid)
    return effects, capture.load(directory), capture.refusals(directory), directory


def fold_replay(session, tree, directory):
    """What the lane makes of those captures: the observations, the session unit, and its record."""
    recovery = {}
    found = reads(records(session, host="vibe"), tree, host="vibe", captures=directory,
                  lane=True, recovery=recovery)
    unit = session_unit(session, tree, "replay", host="vibe", captures=directory, variant="C")
    return {"observations": len(found),
            "symbols": sorted({name for _position, read in found
                               for name in (read["record"].get("symbols") or {})}),
            "units": len((unit or {}).get("units") or ()),
            "retained_chars": sum(len(entry.get("content") or "")
                                  for entry in (unit or {}).get("units") or ()),
            "lane": recovery}


def series_measurement(series, workdir, alias=None):
    """The hook replayed over every attempt of these recorded series, and the fold over their
    captures: the per-session rows and the totals this script publishes. `series` is one path or
    a list of them, so the attempts of one paid run that landed in several output directories are
    measured together."""
    rows, refused = [], Counter()
    totals = Counter()
    for attempt in [attempt for path in ([series] if isinstance(series, str) else series)
                    for attempt in attempts(path)]:
        for session in unified_sessions(attempt):
            tree = os.path.join(attempt, "tree")
            totals["sessions"] += 1
            effects, captured, missed, directory = replay_hook(
                session, tree, os.path.join(workdir, f"session{totals['sessions']:03d}"),
                alias=alias)
            folded = fold_replay(session, tree, directory)
            declarations = {}
            for entry in captured.values():
                for name in entry.get("symbols") or {}:
                    declarations[(entry["path"], name, entry["version"])] = True
            refused.update(missed.values())
            rows.append({"attempt": os.path.basename(attempt), "results": len(effects),
                         "captures": len(captured),
                         "declarations": len(declarations),
                         "files": sorted({entry["path"] for entry in captured.values()}),
                         "refused": dict(Counter(missed.values())),
                         "folded": {key: value for key, value in folded.items()
                                    if key != "lane"}})
            totals["results"] += len(effects)
            totals["captures"] += len(captured)
            totals["declarations"] += len(declarations)
            totals["observations"] += folded["observations"]
            totals["units"] += folded["units"]
    return {"half": "hook-replay",
            "series": [os.path.abspath(path) for path in
                       ([series] if isinstance(series, str) else series)],
            "alias": alias, "sessions": rows,
            "totals": dict(totals), "refused": dict(refused),
            "limit": ("the archived tree is the END state of the attempt, not the file as it stood "
                      "when each result was returned: a window the final tree no longer holds is "
                      "refused `text-not-in-file` here though it may have located then. These counts "
                      "are an indication of what the hook would have captured in a real session, "
                      "never a production result, and no model wrote anything from them.")}


# ---- one real capture, on a real checkout ----------------------------------------------------

def chosen_declaration(root):
    """The first declaration, in path order, of a source file of this checkout that has one.

    Deterministic, and never a file this measurement wrote: only the tree's own files are read.
    """
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(name for name in dirs if name not in (".git", ".venv", "node_modules",
                                                               "__pycache__", "experiments"))
        for name in sorted(names):
            if not name.endswith(SOURCES):
                continue
            path = os.path.join(directory, name)
            try:
                with open(path, "rb") as stream:
                    data = stream.read()
            except OSError:
                continue
            declared, reason = declarations_of(os.path.relpath(path, root), data)
            if reason is not None:
                continue
            entries = outermost(declared)
            entry = entries[0] if entries else None
            if entry is None or not 3 <= entry["lines"] <= 40:
                continue
            return os.path.relpath(path, root), entry
    return None, None


def _write_session(directory, prompt, command, text, call_id="c0"):
    """One finished Vibe unified session holding one settled shell result, in the chunk layout
    `trace.vibe` reads (`tests/fixtures/vibe-unified`'s shape, written as small as the reader
    needs it -- no checksums, as the recorded captures of #188's replay have none either)."""
    directory = os.path.abspath(directory)
    (directory, chunks, journal, generation) = (
        directory, os.path.join(directory, "chunks"), os.path.join(directory, "journal"),
        os.path.join(directory, "generations", "0001"))
    os.makedirs(chunks, exist_ok=True)
    os.makedirs(journal, exist_ok=True)
    os.makedirs(generation, exist_ok=True)
    with open(os.path.join(directory, "CURRENT"), "w", encoding="utf-8") as stream:
        json.dump({"generation": "0001"}, stream)
    messages = [{"message": {"role": "user", "content": [{"type": "text", "text": prompt}]}},
                {"message": {"role": "assistant", "content": [
                    {"type": "tool_call", "id": call_id, "name": "bash",
                     "arguments": {"raw": json.dumps({"command": command})}}]}},
                {"message": {"role": "tool", "content": [{"type": "text", "text": ""}],
                             "tool_call_id": call_id, "outcome": "success"}}]
    effects = [{"type": "effect", "toolCallId": call_id,
                "detail": {"kind": "tool", "toolName": "file_system.bash",
                           "input": {"command": command}},
                "state": {"status": "completed",
                          "output": {"type": "success", "content": [],
                                     "structured_content": {
                                         "command": command, "returncode": 0, "stderr": "",
                                         "stdout": text, "timed_out": False,
                                         "was_truncated": False}}}}]
    with open(os.path.join(chunks, "capture.json"), "w", encoding="utf-8") as stream:
        json.dump(messages, stream)
    with open(os.path.join(chunks, "projection.json"), "w", encoding="utf-8") as stream:
        json.dump(effects, stream)
    with open(os.path.join(generation, "manifest.json"), "w", encoding="utf-8") as stream:
        json.dump({"checkpoint": {"chunks": ["capture"]}, "execution_state": "quiescent",
                   "created_at": "2026-12-13T10:00:00Z",
                   "projection_state": {"chunks": ["projection"]},
                   "recovery_journal_segment": {"path": "journal/0000000000000001.jsonl",
                                                "first_sequence": 1}}, stream)
    with open(os.path.join(journal, "0000000000000001.jsonl"), "w", encoding="utf-8"):
        pass
    with open(os.path.join(directory, "meta.json"), "w", encoding="utf-8") as stream:
        json.dump({"session_id": os.path.basename(directory),
                   "end_time": "2026-12-13T11:00:00+00:00"}, stream)
    return directory


def checkout_measurement(root, workdir):
    """One real read-time capture on a real checkout, folded end to end with a fake proposer.

    The candidate stands in for what a model would answer: identifying what the ENGINE does with a
    symbolic citation is the point, so no model is called and no quality is claimed.
    """
    root = os.path.abspath(root)
    path, declaration = chosen_declaration(root)
    if path is None:
        raise SystemExit(f"no source file of {root} declares anything to print")
    with open(os.path.join(root, path), encoding="utf-8") as stream:
        lines = stream.read().split("\n")
    first = declaration["offset"]
    last = first + declaration["lines"] - 1
    text = "\n".join(lines[first - 1:last]) + "\n"        # what `sed -n 'a,bp' file` prints
    command = f"sed -n '{first},{last}p' {path}"
    session = _write_session(os.path.join(workdir, "session"), "what does this do?", command, text)
    store = Store(os.path.join(workdir, "captures"))
    ctx = SimpleNamespace(repo=SimpleNamespace(root=root))
    capture.record(store, "readtime", ctx, post_tool(
        {"name": "file_system.bash", "tool_call_id": "c0", "input": {"command": command},
         "status": "completed",
         "structured": {"command": command, "returncode": 0, "stderr": "", "stdout": text,
                        "timed_out": False, "was_truncated": False}}, "readtime"),
        scope=Scope(root), host="vibe")
    directory = capture.session_dir(store, "readtime")
    captured = capture.load(directory)
    entry = captured.get("c0")
    stage = Knowledge("measure")
    stage.variant = "C"
    stage.workspace = root
    stage.host = "vibe"
    stage.update(session, iid="readtime", captures=directory)
    view = stage.digest.view()
    catalogue = view["excerpts"]
    ref = catalogue[0]["refs"][0] if catalogue else None
    candidate = {"id": "readtime-declaration", "claim": f"{declaration['symbol']} is declared here",
                 "injection": f"{path}'s {declaration['symbol']} is the declaration the shell printed",
                 "sources": [{"ref": ref, "symbol": declaration["symbol"]}] if ref else [],
                 "detector": {"kind": "proof"}}
    admitted, reason = stage._admit(candidate)
    delivery = stage.selection(mentions=[(declaration["symbol"], path, first, "symbol")])
    return {"half": "checkout", "root": root, "path": path, "command": command,
            "window": [first, declaration["lines"]], "symbol": declaration["symbol"],
            "captured": bool(entry),
            "capture": None if entry is None else {
                "path": entry["path"], "version": entry["version"], "offset": entry["offset"],
                "lines": entry["lines"], "total_lines": entry["total_lines"],
                "declarations": entry.get("declarations"),
                "proof_sha256": (entry.get("symbols") or {}).get(declaration["symbol"], {})
                .get("sha256")},
            "catalogue": [{"path": item["path"], "symbols": item.get("symbols"),
                           "refs": item["refs"], "chars": len(item.get("text") or "")}
                          for item in catalogue],
            "admitted": bool(admitted), "reason": None if admitted else reason,
            "delivered_chars": sum(len(card) for card in delivery),
            "delivered": bool(delivery)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--series", action="append",
                        help="a recorded series of attempts to replay the hook over; repeatable")
    parser.add_argument("--checkout", help="a real checkout to capture one declaration from")
    parser.add_argument("--alias",
                        help="the checkout path a recorded session used, read as each attempt's "
                             "archived tree: only the call is rewritten, never the result's text")
    parser.add_argument("--out", help="where to write report.json (nothing is committed)")
    args = parser.parse_args(argv)
    if not args.series and not args.checkout:
        parser.error("give --series, --checkout, or both")
    report = {"schema": "readtime-captures/1"}
    with tempfile.TemporaryDirectory(prefix="te-190-") as workdir:
        if args.series:
            report["hook_replay"] = series_measurement(args.series,
                                                       os.path.join(workdir, "series"),
                                                       alias=args.alias)
        if args.checkout:
            report["checkout"] = checkout_measurement(args.checkout,
                                                      os.path.join(workdir, "checkout"))
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as stream:
            json.dump(report, stream, indent=1, sort_keys=True)
            stream.write("\n")
    print(json.dumps(report, indent=1, sort_keys=True))
    return report


if __name__ == "__main__":
    main()
