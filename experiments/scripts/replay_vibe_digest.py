"""Offline replay of a recorded Vibe benchmark series through the Code Memory digest (#95).

Reads what a paid run left behind -- its rows, its per-attempt native exports and the roots it
attested -- and folds them through the Code Memory stage in the order they ran, answering each
proposer tick with the reply that run logged. No model is called, no state is written and no
product code changes: this is the diagnostic half of #95, where the digest's selection and
admission's proofs are read. Generation quality, injection and net saving are not measured here.

The fold mirrors `experiments.te_bench.code_memory_stage.CodeMemoryStage._fold_attempts`: one unit
per attested attempt, proved against that attempt's own root, then one fold for the task so the
cadence advances once however many attempts it took.

Usage:
    python experiments/scripts/replay_vibe_digest.py \
        --series CORPUS/results/<bench>/code-memory-only/calculator_s0 \
        --calls CORPUS/results/logs/optimizer_calls.jsonl \
        --state CORPUS/results/<bench>/code-memory-only/calculator_s0/code_memory_state/<series>.json \
        --out /tmp/replay-95

Writes `cycles.jsonl` (one line per fold) and `replay.json` (provenance, measures, the
reconciliation with the recorded state) under `--out`. Diagnostic only: nothing is committed.

Each attempt is measured at the exact pre-retention point -- the consolidated observations
`session_unit` hands to `_retain` -- so a session that really crossed the budget is reported
as over budget even though what survives `_retain` never does (#95, PR #105).
"""
import argparse
import copy
import glob
import json
import os
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from manifest_vibe_corpus import ManifestIntegrityError, verified_file_path

import tokeneconomizer.code_memory.digest as digest_engine
from tokeneconomizer.code_memory.digest import BUDGET, SESSIONS, citable, session_unit, unit_chars
from tokeneconomizer.code_memory.provenance import Scope
from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.microskills import distiller as microskills
from tokeneconomizer.microskills.distiller import parse_payload


class RecordedProposer:
    """The proposer as the paid run left it: the reply logged for the task being folded.

    A tick with no recorded reply is an error, never an empty answer: a collection gap would
    otherwise read as a cycle that proposed nothing (#96, story 11).
    """

    def __init__(self, replies):
        self.replies = replies
        self.task = None
        self.prompts = []

    def __call__(self, prompt, model):
        self.prompts.append(prompt)
        if self.task not in self.replies:
            raise LookupError(f"no recorded proposer reply for {self.task!r}")
        return self.replies[self.task], None


def recorded_replies(path):
    """The replies the run logged, by the task whose fold asked for them."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                call = json.loads(line)
                out[call["instance_id"]] = call.get("response") or ""
    return out


def task_dirs(series):
    """The series' task directories in the order the harness ran them."""
    dirs = [d for d in glob.glob(os.path.join(series, "2026*__*"))
            if os.path.isfile(os.path.join(d, "row.json"))]
    return sorted(dirs, key=lambda d: int(os.path.basename(d).split("__")[1]))


class _RetentionProbe:
    """Measures what `session_unit` hands to `_retain`, without changing retention.

    `session_unit` resolves `_retain` as a module global at call time, so wrapping the digest
    module's `_retain` for the duration of one absorb captures the consolidated observations
    exactly at the pre-retention point (`session["units"] = _retain(_consolidate(...))`) while
    the original function still decides what stays. The try/finally of the context manager
    keeps the product module whole even when the absorb raises.
    """

    def __init__(self):
        self._original = None
        self.consolidated = []

    def __enter__(self):
        self._original = digest_engine._retain
        probe = self

        def _measured(units):
            probe.consolidated.append(list(units))
            return probe._original(units)

        digest_engine._retain = _measured
        return self

    def __exit__(self, exc_type, exc, tb):
        digest_engine._retain = self._original
        return False


def _pre_retain(consolidated):
    """One session's consolidated observations exactly as `_retain` received them: the pressure
    the budget was asked to absorb, before anything was dropped."""

    return {"observations": len(consolidated),
            "chars": sum(unit_chars(u) for u in consolidated),
            "refs": [ref for u in consolidated for ref in u["refs"]],
            "comments": sum(len(u.get("comments") or ()) for u in consolidated),
            "comment_chars": sum(len(c["text"]) for u in consolidated
                                 for c in (u.get("comments") or ()))}


def _last_consolidated_pre_retain(probe, unit):
    """The pre-retention pressure of the session just absorbed, or None when the absorb
    produced no unit or no consolidated observation -- the same guard both callers apply."""
    if unit is None or not probe.consolidated:
        return None
    return _pre_retain(probe.consolidated[-1])


def measure_session(transcript, root, iid, host="vibe", captures=None, scope=None, attempt=None):
    """Run one session through `session_unit` under the retention probe and return its report
    row -- the same row `replay` keeps per attempt. The measurement seam the tests drive:
    pre-retention pressure is captured where `_retain` is called, retention itself unchanged.
    """

    with _RetentionProbe() as probe:
        unit = session_unit(transcript, root, iid, host=host, captures=captures,
                            scope=scope if scope is not None else Scope(root))
    pre = _last_consolidated_pre_retain(probe, unit)
    attempt = attempt if attempt is not None else {"id": iid, "transcript": transcript,
                                                   "root": root}
    return _unit_row(attempt, unit, pre)


def _unit_row(attempt, unit, pre=None, transcript_present=None):
    """One attempt's digest unit as the replay keeps it: pre/post-retention sizes, whether the
    consolidated observations crossed the budget BEFORE `_retain` dropped what did not fit,
    what retention discarded, and whether the tree it was read in still exists to verify a
    proof against."""

    retained = unit["units"] if unit else []
    sizes = [unit_chars(u) for u in retained]
    if pre is None:
        pre = {"observations": 0, "chars": 0, "refs": [], "comments": 0, "comment_chars": 0}
    retained_refs = [ref for u in retained for ref in u["refs"]]
    retained_comments = sum(len(u.get("comments") or ()) for u in retained)
    retained_comment_chars = sum(len(c["text"]) for u in retained
                                 for c in (u.get("comments") or ()))
    return {"attempt": attempt["id"], "transcript": attempt["transcript"],
            "root": attempt["root"], "root_present": os.path.isdir(attempt["root"]),
            "transcript_present": transcript_present,
            "absorbed": unit is not None,
            "observations": len(sizes), "chars": sum(sizes),
            "pre_retain_chars": pre["chars"], "pre_retain_observations": pre["observations"],
            "over_budget": pre["chars"] > BUDGET,
            "discarded_observations": pre["observations"] - len(sizes),
            "retained_refs": retained_refs,
            "discarded_refs": [ref for ref in pre["refs"] if ref not in retained_refs],
            "discarded_comments": pre["comments"] - retained_comments,
            "discarded_comment_chars": pre["comment_chars"] - retained_comment_chars,
            "citable": sum(1 for u in retained if citable(u)),
            "paths": sorted({u["path"] for u in retained})}


def parseable(raw):
    """Whether a logged reply is the whole answer: before #95 the harness logged
    `text[:4000]`, so a longer reply in the pre-#95 / #102 corpus is stored cut and its
    candidates cannot be replayed from that log; from this branch on the harness logs the
    whole reply."""
    try:
        json.loads(raw)
    except ValueError:
        return False
    return True


def attempt_ref(attempt_id, index, root, transcript):
    """One attempt as the fold reads it: the four facts, from either source.

    A directory walk spells them in `row.json -> code_memory_attempts`, the manifest in an
    `attempts[]` entry. Both project them here, so `_fold` never learns which one it got.
    """
    return {"id": attempt_id, "index": index, "root": root, "transcript": transcript}


def task_line(task, run_dir, attempts, resolved, reply):
    """One task of a series as the fold reads it: the same five facts from either source.

    `series_lines` reads a results tree, `manifest_corpus` reads a document; a second shape
    for the same five facts is a second place for them to disagree.
    """
    return {"task": task, "run_dir": run_dir, "attempts": list(attempts),
            "resolved": resolved, "reply": reply}


def series_lines(series, replies):
    """The cell's tasks in stream order, read ONCE: lines, series key, cadence.

    The three come out of the same pass because a second read is a second chance to
    disagree about which series or which cadence the fold was handed.
    """
    rows = []
    for run_dir in task_dirs(series):
        with open(os.path.join(run_dir, "row.json"), encoding="utf-8") as fh:
            rows.append((run_dir, json.load(fh)))
    lines = []
    for run_dir, row in rows:
        attested = (row.get("code_memory_attempts") or {}).get("attempts") or []
        lines.append(task_line(
            row.get("instance"), run_dir,
            [attempt_ref(a.get("id"), a.get("index"), a.get("root"), a.get("transcript"))
             for a in attested],
            row.get("resolved"), replies.get(row.get("instance"))))
    return lines, _series_of(rows), _every_of(rows)


def _series_of(rows):
    """The Code Memory series the cell ran, as one of its rows recorded it."""
    return next((row["code_memory_attempts"]["series"] for _dir, row in rows
                 if (row.get("code_memory_attempts") or {}).get("series")), None)


def _every_of(rows):
    """The proposer cadence the cell ran at, as one of its rows recorded it."""
    return int(next((row["code_memory_config"]["propose_every"] for _dir, row in rows
                     if (row.get("code_memory_config") or {}).get("propose_every"))
                    or microskills.PROPOSE_EVERY))


def manifest_corpus(manifest, root, run=None):
    """The fold's inputs, read from the manifest ALONE: no glob, no row, no calls path.

    The manifest names its own runs, the lines of the cell that ran a Code Memory channel in
    stream order, its series and cadence, each attested attempt's root and transcript, the
    proposer log the replies are logged in and the state to reconcile against. `root` is
    where the corpus lives (the traces are out of git by design, AC4), so it is the one thing
    the document cannot carry: an absolute path in a versioned manifest would pin it to one
    machine.

    `declared` is what the DOCUMENT says about this cell -- tasks, attempts, paid ticks,
    candidates -- so a loader can state what it got from the artifact alone, before it ever
    asks the traces for a byte.
    """
    candidates = []
    for doc in manifest.get("runs") or []:
        if run is not None and doc["id"] != run:
            continue
        candidates += [(doc, cell) for cell in doc.get("cells") or [] if cell.get("series")]
    if not candidates:
        raise SystemExit("this manifest names no cell that ran a Code Memory channel (no "
                         "series) in the run you asked for, so there is nothing to fold")
    if len(candidates) > 1:
        named = ", ".join(f"{doc['id']}/{cell['cell']}" for doc, cell in candidates)
        raise SystemExit(f"this manifest names more than one Code Memory series ({named}): "
                         "name the run to fold with --run, a single replay folds a single "
                         "cell")
    doc, cell = candidates[0]
    calls = verified_file_path(root, (doc.get("ledger") or {}).get("calls"))
    replies = recorded_replies(calls) if calls and os.path.isfile(calls) else {}
    lines = []
    for line in doc["lines"]:
        if not line["source_path"].startswith(cell["cell"] + "/"):
            continue
        attempt_dir = os.path.join(root, os.path.dirname(line["source_path"]))
        attempts = []
        for attempt in line["attempts"]:
            if not attempt.get("attested"):
                continue
            verified_file_path(root, attempt.get("transcript"))
            attested_root = (attempt.get("root") or {}).get("rel")
            attempts.append(attempt_ref(
                attempt["id"], attempt.get("index"),
                os.path.join(attempt_dir, attested_root) if attested_root else "",
                (attempt.get("transcript") or {}).get("rel") or ""))
        lines.append(task_line(line["instance"], attempt_dir, attempts,
                               (line.get("verdicts") or {}).get("resolved"),
                               replies.get(line["instance"])))
    state = verified_file_path(root, cell.get("state"))
    return {"run": doc["id"], "role": doc["role"],
            "key": cell["series"], "cell": cell["cell"],
            "every": int((cell.get("code_memory_config") or {}).get("propose_every")
                         or microskills.PROPOSE_EVERY),
            "lines": lines,
            "attempts": sum(len(line["attempts"]) for line in lines),
            # What the DOCUMENT alone states, so a loader can say what it got for free.
            "declared": {"tasks": len(lines),
                         "attempts": sum(1 for line in doc["lines"]
                                         if line["source_path"].startswith(
                                             cell["cell"] + "/")
                                         for attempt in line["attempts"]
                                         if attempt.get("attested")),
                         "ticks": (doc.get("ledger") or {}).get("ticks") or 0,
                         "candidates": ((doc.get("ledger") or {}).get("reply_summary")
                                        or {}).get("candidates_total"),
                         "state_counters": (cell.get("state") or {}).get("counters")},
            "calls": calls, "replies_present": bool(replies),
            "state": state}


def replay(series, replies):
    """Fold a recorded series through the Code Memory stage, directory walk first."""
    lines, key, every = series_lines(series, replies)
    if not lines:
        raise SystemExit(f"no task directory with a row.json under {series}")
    return _fold(key, every, lines)


def replay_manifest(manifest, root, run=None):
    """Fold the manifest's Code Memory cell, and hand back what the document named.

    Returns `(stage, units, cycles, series, corpus)`; `corpus` is `manifest_corpus`'s own
    reading, so a caller reports the cell, the attempt count and the state path from the SAME
    pass it folded -- a second read is a second chance to disagree.
    """
    corpus = manifest_corpus(manifest, root, run)
    stage, units, cycles, key = _fold(corpus["key"], corpus["every"], corpus["lines"],
                                      strict=False)
    return stage, units, cycles, key, corpus


def _fold(key, every, lines, strict=True):
    """Fold `lines` through the Code Memory stage, proposing only what the run recorded.

    `strict` is the directory-walk contract: a tick with no recorded reply is an error,
    because a collection gap would otherwise read as a cycle that proposed nothing
    (#96, story 11). A manifest-driven fold is allowed to be degraded instead -- a corpus
    that is not on disk has no transcripts and no replies -- so it records what it could
    not do and carries on with the next task rather than failing the whole report.

    An attested transcript is what the row names, file or directory: Vibe writes its session
    as a unified session DIRECTORY, so an attempt of a recorded cell attests a
    `vibe-export-*/session` directory rather than a jsonl file. Presence is what this walk
    asks; whether the recording is readable is `vibe.messages`' answer, which fails closed.
    """
    runner = RecordedProposer({line["task"]: line["reply"] for line in lines
                               if line.get("reply") is not None})
    stage = CodeMemory(key, runner=runner, model="replay")
    stage.host = "vibe"
    previous = microskills.PROPOSE_EVERY
    microskills.PROPOSE_EVERY = every
    units, cycles = [], []
    try:
        for line in lines:
            run_dir, attempts = line["run_dir"], line["attempts"]
            instance = line["task"]
            # An unreached task ran nothing: it learns nothing and does not move the cadence.
            if not attempts:
                cycles.append({"task": instance, "attempts": [], "now": stage.now,
                               "last_propose": stage.last_propose, "tick": False,
                               "folded": False,
                               "skipped": "no attested attempt: unreached or unattested"})
                continue
            readable = [a for a in attempts
                        if os.path.exists(os.path.join(run_dir, a["transcript"]))]
            if not readable:
                # The traces are out of git (AC4), so a manifest alone has no transcript to
                # read. Name that, and do not pretend the task folded.
                for attempt in attempts:
                    units.append(_unit_row(attempt, None, None, transcript_present=False))
                cycles.append({"task": instance,
                               "attempts": [a["id"] for a in attempts], "now": stage.now,
                               "last_propose": stage.last_propose, "tick": False,
                               "folded": False,
                               "skipped": f"no transcript on disk under {run_dir}"})
                continue
            final = attempts[-1]
            stage.workspace = final["root"]
            # Admission's second control: the contract must hold in the tree the task ended in.
            stage.final_root = final["root"]
            for attempt in attempts:
                # Only this attempt's tree: an observation keeps the root it was read in.
                stage.workspace = attempt["root"]
                transcript = os.path.join(run_dir, attempt["transcript"])
                present = os.path.exists(transcript)
                if not present:
                    units.append(_unit_row(attempt, None, None, transcript_present=False))
                    continue
                with _RetentionProbe() as probe:
                    unit = stage.absorb(transcript, iid=attempt["id"], captures=None,
                                        scope=Scope(None, (attempt["root"],)))
                pre = _last_consolidated_pre_retain(probe, unit)
                units.append(_unit_row(attempt, unit, pre, transcript_present=True))
            stage.workspace = final["root"]
            # The state as admission will see it, before this fold's own tick: taking it here
            # keeps the per-candidate verdicts exact without admitting anything twice.
            before = copy.deepcopy(stage)
            before.runner = None
            runner.task = instance
            asked = len(runner.prompts)
            try:
                stage.update(os.path.join(run_dir, "transcript.jsonl"), iid=instance,
                             resolved=line.get("resolved"), absorb_digest=False)
            except LookupError as exc:
                if strict:
                    raise
                cycles.append({"task": instance, "attempts": [a["id"] for a in attempts],
                               "now": stage.now, "last_propose": stage.last_propose,
                               "tick": None, "folded": False,
                               "skipped": f"no recorded proposer reply: {exc}"})
                break
            ticked = len(runner.prompts) > asked
            verdicts = []
            if ticked:
                before.now = stage.now
                _extractors, specs = parse_payload(line.get("reply"))
                for spec in specs:
                    admitted, reason = copy.deepcopy(before)._admit(spec)
                    verdicts.append({"id": spec.get("id"), "admitted": admitted,
                                     "reason": reason,
                                     "sources": [e.get("ref") for e in
                                                 (spec.get("sources") or [])]})
            digest = stage.digest
            cycles.append({
                "task": instance, "attempts": [a["id"] for a in attempts],
                "now": stage.now, "last_propose": stage.last_propose, "tick": ticked,
                "folded": True,
                "reply_parseable": parseable(line.get("reply")) if ticked else None,
                # The whole context the proposer was rendered, catalogue and messages included.
                "prompt_chars": len(runner.prompts[-1]) if ticked else None,
                "digest_sessions": [s["id"] for s in digest.sessions],
                "digest_units": sum(len(s["units"]) for s in digest.sessions),
                "digest_chars": sum(unit_chars(u) for s in digest.sessions for u in s["units"]),
                "citable_units": sum(1 for s in digest.sessions for u in s["units"]
                                     if citable(u)),
                "facts_total": len(stage.facts),
                "admitted_here": sum(1 for v in verdicts if v["admitted"]),
                "rejected": dict(stage.rejected or {}),
                "verdicts": verdicts,
            })
    finally:
        microskills.PROPOSE_EVERY = previous
    return stage, units, cycles, key


def reconcile(stage, state_path):
    """The replay against the state the run saved, field by field."""
    recorded = json.load(open(state_path, encoding="utf-8"))
    sessions = (recorded.get("digest") or {}).get("sessions") or []
    return {
        "recorded_state": state_path,
        "now": {"replay": stage.now, "recorded": recorded.get("now")},
        "last_propose": {"replay": stage.last_propose, "recorded": recorded.get("last_propose")},
        "facts": {"replay": len(stage.facts), "recorded": len(recorded.get("facts") or {})},
        "digest_sessions": {
            "replay": [s["id"] for s in stage.digest.sessions],
            "recorded": [s.get("id") for s in sessions],
        },
        "recorded_sessions_have_seq": all(isinstance(s.get("seq"), int) for s in sessions),
    }


def measures(units, cycles, stage):
    """What the replay can and cannot decide about #95's ranking variants."""
    ticks = [c for c in cycles if c["tick"]]
    # Cycles the fold really ran: a skipped one carries no digest observation to compare.
    folded = [c for c in cycles if "digest_sessions" in c]
    parsed = sum(len(c["verdicts"]) for c in ticks)
    return {
        "sha": _sha(),
        "window": SESSIONS, "budget": BUDGET,
        # A cycle this run could not fold (no transcript, or a tick with no recorded reply)
        # is counted apart: reporting it as folded would be the "pretend" AC5 forbids.
        "tasks_folded": sum(1 for c in cycles if c.get("folded", True)),
        "tasks_skipped": sum(1 for c in cycles if c.get("folded") is False),
        "attempts_absorbed": len(units),
        # Of those, how many produced a digest unit at all. A released workspace makes
        # `session_unit` yield none, so this is 0 on a corpus whose roots are gone -- the
        # difference between "folded through absorb" and "was observable".
        "attempts_with_unit": sum(1 for u in units if u["absorbed"]),
        "attempts_without_observation": sum(1 for u in units if not u["pre_retain_observations"]),
        "sessions_over_budget": sum(1 for u in units if u["over_budget"]),
        "sessions_truncated": sum(1 for u in units if u["discarded_observations"] > 0),
        "sessions_with_several_observations": sum(1 for u in units if u["observations"] > 1),
        "largest_session_chars": max((u["pre_retain_chars"] for u in units), default=0),
        "largest_session_chars_retained": max((u["chars"] for u in units), default=0),
        "discarded_observations": sum(u["discarded_observations"] for u in units),
        "discarded_refs": sum(len(u["discarded_refs"]) for u in units),
        "discarded_comment_chars": sum(u["discarded_comment_chars"] for u in units),
        "ticks": len(ticks),
        "ticks_with_unparseable_reply": sum(1 for c in ticks if not c["reply_parseable"]),
        "candidates_parsed": parsed,
        "admitted_total": len(stage.facts),
        "refusals": _merge(c["rejected"] for c in ticks),
        "digest_advanced": len(folded) > 1 and (folded[-1]["digest_sessions"]
                                                != folded[0]["digest_sessions"]),
        # `_retain` keeps a session's first units while they fit and stops at the first that
        # does not, so ranking decides only where the observations overflow the budget.
        # Several observations in a session that fits are all retained in read order: that is
        # the precondition for a ranking to matter, not the pressure that makes one matter.
        "ranking_observable": any(u["over_budget"] for u in units),
        "budget_headroom": BUDGET - max((u["pre_retain_chars"] for u in units), default=0),
        # A proof is verified against the tree the observation was read in. A run that released
        # its trees leaves nothing to verify against, and every candidate then reads as a stale
        # proof -- a corpus gap that must not be mistaken for a code change (#95, #102).
        "roots_present": sum(1 for u in units if u["root_present"]),
        "roots_missing": sum(1 for u in units if not u["root_present"]),
        # Whether the transcript each attempt was read from is on disk at all. A manifest
        # alone has none: the traces are out of git, so this is the honest zero, not a bug.
        "transcripts_present": sum(1 for u in units if u.get("transcript_present") is True),
        "transcripts_missing": sum(1 for u in units if u.get("transcript_present") is False),
    }


def _merge(dicts):
    out = {}
    for d in dicts:
        for k, v in d.items():
            out[k] = out.get(k, 0) + v
    return dict(sorted(out.items()))


def _sha():
    try:
        return subprocess.run(["git", "-C", REPO, "rev-parse", "HEAD"], capture_output=True,
                              text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def print_reconciliation(report):
    """Each reconciled field as `same` or `DIFFERS`, with both sides: the one place a replay
    renders that verdict, so every replay reports it the same way."""
    for field, pair in (report.get("reconciliation") or {}).items():
        if isinstance(pair, dict) and "replay" in pair:
            same = "same" if pair["replay"] == pair["recorded"] else "DIFFERS"
            print(f"  {field}: {same} (replay {pair['replay']!r}, recorded {pair['recorded']!r})")


def load(args):
    """The fold's inputs and what they came from: ONE branch, taken once.

    Two sources, one result shape. A caller that still has to ask which source it used is a
    caller that will report the same figure twice and disagree with itself.
    """
    if args.manifest:
        root = args.root or os.path.dirname(os.path.abspath(args.manifest))
        with open(args.manifest, encoding="utf-8") as fh:
            manifest = json.load(fh)
        stage, units, cycles, key, corpus = replay_manifest(manifest, root, args.run)
        return {"fold": (stage, units, cycles, key), "corpus": corpus,
                "state": corpus["state"],
                "provenance": {"source": "manifest",
                               "path": os.path.abspath(args.manifest),
                               "root": os.path.abspath(root),
                               "run": corpus["run"], "role": corpus["role"],
                               "corpus_present": os.path.isdir(
                                   os.path.join(root, corpus["cell"])),
                               "folded_cell": corpus["cell"],
                               "attempts": corpus["attempts"],
                               "calls": corpus["calls"],
                               "replies_present": corpus["replies_present"],
                               "declared": corpus["declared"]}}
    stage, units, cycles, key = replay(args.series, recorded_replies(args.calls))
    return {"fold": (stage, units, cycles, key), "corpus": None, "state": args.state,
            "provenance": {"source": "directory", "path": os.path.abspath(args.series)}}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", help="a corpus manifest to fold from, instead of a "
                                       "directory walk (see manifest_vibe_corpus.py). It "
                                       "names the tasks, the attested attempts, the series, "
                                       "the cadence, the paid ticks and the state; what it "
                                       "cannot carry is the traces themselves (AC4 keeps "
                                       "them out of git), so a fold with --manifest alone "
                                       "reads none and says so")
    ap.add_argument("--root", help="where the manifest's relative paths resolve (default: "
                                   "the manifest's own directory). The traces themselves are "
                                   "out of git, so a manifest alone reports them missing")
    ap.add_argument("--run", help="which run of the manifest to fold (default: the one run "
                                  "whose cell ran a Code Memory channel)")
    ap.add_argument("--series", help="the cell the run wrote, e.g. .../calculator_s0")
    ap.add_argument("--calls", help="the run's optimizer_calls.jsonl")
    ap.add_argument("--state", help="the series' saved code_memory_state file, to reconcile against")
    ap.add_argument("--out", required=True, help="where cycles.jsonl and replay.json go")
    args = ap.parse_args()

    if args.manifest:
        if args.series or args.calls or args.state:
            ap.error("--manifest replaces --series/--calls/--state: a manifest names them "
                     "itself")
    elif args.run:
        ap.error("--run names a run OF A MANIFEST; pass --manifest with it")
    elif not (args.series and args.calls):
        ap.error("pass either --manifest, or --series and --calls")

    os.makedirs(args.out, exist_ok=True)
    try:
        loaded = load(args)
    except ManifestIntegrityError as exc:
        ap.exit(1, f"{exc}\n")
    stage, units, cycles, key = loaded["fold"]
    state, provenance = loaded["state"], loaded["provenance"]
    with open(os.path.join(args.out, "cycles.jsonl"), "w", encoding="utf-8") as fh:
        for cycle in cycles:
            fh.write(json.dumps(cycle) + "\n")
    report = {"series": key,
              "corpus": os.path.abspath(provenance.get("root") or provenance["path"]),
              "measures": measures(units, cycles, stage), "attempts": units,
              "cycles": cycles, "provenance": provenance}
    if state and os.path.isfile(state):
        report["reconciliation"] = reconcile(stage, state)
    elif state:
        # The manifest names the state the run saved, and it is not on this machine: the
        # replay says so instead of reconciling against nothing.
        report["reconciliation_absent"] = state
    with open(os.path.join(args.out, "replay.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)

    m = report["measures"]
    print(f"series {key}\nreplay at {m['sha']}, window {m['window']}, budget {m['budget']}")
    print(f"input {provenance['source']}: {provenance['path']}")
    if loaded["corpus"]:
        declared = provenance["declared"]
        present = "present" if provenance["corpus_present"] else "ABSENT"
        print(f"  the document alone names {declared['tasks']} tasks, "
              f"{declared['attempts']} attested attempts, {declared['ticks']} paid ticks and "
              f"{declared['candidates']} candidates of run {provenance['run']} "
              f"({provenance['role']}), cell {provenance['folded_cell']}; corpus {present} "
              f"at {provenance['root']}")
        print(f"  what the document cannot carry: the trace bytes "
              f"({m['transcripts_present']}/{len(units)} attested transcripts here, "
              f"{m['roots_present']}/{m['attempts_absorbed']} attempt roots) and the replies' "
              f"text -- the ledger pins their digests, never their words. AC4 keeps both out "
              f"of git, so {m['tasks_folded']} tasks fold")
    print(f"tasks {m['tasks_folded']} folded ({m['tasks_skipped']} skipped), attempts "
          f"{m['attempts_absorbed']} ({m['attempts_without_observation']} with no observation)")
    print(f"ticks {m['ticks']} ({m['ticks_with_unparseable_reply']} with an unparseable logged "
          f"reply), candidates {m['candidates_parsed']}, admitted {m['admitted_total']}, "
          f"refusals {m['refusals']}")
    print(f"largest session {m['largest_session_chars']} chars before retention "
          f"({m['largest_session_chars_retained']} retained), headroom {m['budget_headroom']}; "
          f"over budget {m['sessions_over_budget']}, truncated {m['sessions_truncated']} "
          f"(discarded observations {m['discarded_observations']}, refs {m['discarded_refs']}, "
          f"comment chars {m['discarded_comment_chars']}); several "
          f"observations {m['sessions_with_several_observations']}")
    print(f"ranking observable: {m['ranking_observable']}")
    print(f"attempt roots on disk: {m['roots_present']}/{m['attempts_absorbed']}")
    if m["roots_present"] < m["attempts_absorbed"]:
        print(f"!! {m['attempts_absorbed'] - m['roots_present']} roots are gone: every proof they "
              f"held reads as stale, so this corpus cannot replay admission. A run with "
              f"TE_KEEP_WORKSPACES=1 keeps them.")
    if m["transcripts_missing"]:
        print(f"!! {m['transcripts_missing']} of {len(units)} attested attempts have no "
              f"transcript under the corpus root: a manifest alone cannot read the traces, "
              f"which is why they are out of git. Pass --root <results cell> when the corpus "
              f"is on this machine.")
    if "reconciliation" in report:
        print_reconciliation(report)
    elif "reconciliation_absent" in report:
        print(f"reconciliation skipped: no saved state at {report['reconciliation_absent']}")
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
