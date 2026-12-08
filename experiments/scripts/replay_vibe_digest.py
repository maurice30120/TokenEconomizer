"""Offline replay of a recorded Vibe benchmark series through the Knowledge digest (#95).

Reads what a paid run left behind -- its rows, its per-attempt native exports and the roots it
attested -- and folds them through the Knowledge stage in the order they ran, answering each
proposer tick with the reply that run logged. No model is called, no state is written and no
product code changes: this is the diagnostic half of #95, where the digest's selection and
admission's proofs are read. Generation quality, injection and net saving are not measured here.

The fold mirrors `experiments.te_bench.knowledge_stage.KnowledgeStage._fold_attempts`: one unit
per attested attempt, proved against that attempt's own root, then one fold for the task so the
cadence advances once however many attempts it took.

Usage:
    python experiments/scripts/replay_vibe_digest.py \
        --series CORPUS/results/<bench>/knowledge-only/calculator_s0 \
        --calls CORPUS/results/logs/optimizer_calls.jsonl \
        --state CORPUS/results/<bench>/knowledge-only/calculator_s0/knowledge_state/<series>.json \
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

import tokeneconomizer.knowledge.digest as digest_engine
from tokeneconomizer.knowledge.digest import BUDGET, SESSIONS, citable, session_unit, unit_chars
from tokeneconomizer.knowledge.provenance import Scope
from tokeneconomizer.knowledge.stage import Knowledge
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


def _unit_row(attempt, unit, pre=None):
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


def replay(series, replies):
    """Fold the series through the Knowledge stage, proposing only what the run recorded."""
    runner = RecordedProposer(replies)
    dirs = task_dirs(series)
    rows = [json.load(open(os.path.join(d, "row.json"), encoding="utf-8")) for d in dirs]
    key = rows[0]["knowledge_attempts"]["series"]
    every = int((rows[0].get("knowledge_config") or {}).get("propose_every")
                or microskills.PROPOSE_EVERY)
    stage = Knowledge(key, runner=runner, model="replay")
    stage.host = "vibe"
    previous = microskills.PROPOSE_EVERY
    microskills.PROPOSE_EVERY = every
    units, cycles = [], []
    try:
        for run_dir, row in zip(dirs, rows):
            attempts = (row.get("knowledge_attempts") or {}).get("attempts") or []
            # An unreached task ran nothing: it learns nothing and does not move the cadence.
            if not attempts:
                continue
            final = attempts[-1]
            stage.workspace = final["root"]
            # Admission's second control: the contract must hold in the tree the task ended in.
            stage.final_root = final["root"]
            for attempt in attempts:
                # Only this attempt's tree: an observation keeps the root it was read in.
                stage.workspace = attempt["root"]
                with _RetentionProbe() as probe:
                    unit = stage.absorb(os.path.join(run_dir, attempt["transcript"]),
                                        iid=attempt["id"], captures=None,
                                        scope=Scope(None, (attempt["root"],)))
                pre = _last_consolidated_pre_retain(probe, unit)
                units.append(_unit_row(attempt, unit, pre))
            stage.workspace = final["root"]
            # The state as admission will see it, before this fold's own tick: taking it here
            # keeps the per-candidate verdicts exact without admitting anything twice.
            before = copy.deepcopy(stage)
            before.runner = None
            instance = row.get("instance")
            runner.task = instance
            asked = len(runner.prompts)
            stage.update(os.path.join(run_dir, "transcript.jsonl"), iid=instance,
                         resolved=row.get("resolved"), absorb_digest=False)
            ticked = len(runner.prompts) > asked
            verdicts = []
            if ticked:
                before.now = stage.now
                _extractors, specs = parse_payload(replies[instance])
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
                "reply_parseable": parseable(replies[instance]) if ticked else None,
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
    parsed = sum(len(c["verdicts"]) for c in ticks)
    return {
        "sha": _sha(),
        "window": SESSIONS, "budget": BUDGET,
        "tasks_folded": len(cycles),
        "attempts_absorbed": len(units),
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
        "digest_advanced": bool(cycles) and cycles[-1]["digest_sessions"] != cycles[0]["digest_sessions"],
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


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--series", required=True, help="the cell the run wrote, e.g. .../calculator_s0")
    ap.add_argument("--calls", required=True, help="the run's optimizer_calls.jsonl")
    ap.add_argument("--state", help="the series' saved knowledge_state file, to reconcile against")
    ap.add_argument("--out", required=True, help="where cycles.jsonl and replay.json go")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    stage, units, cycles, key = replay(args.series, recorded_replies(args.calls))
    with open(os.path.join(args.out, "cycles.jsonl"), "w", encoding="utf-8") as fh:
        for cycle in cycles:
            fh.write(json.dumps(cycle) + "\n")
    report = {"series": key, "corpus": os.path.abspath(args.series),
              "measures": measures(units, cycles, stage), "attempts": units, "cycles": cycles}
    if args.state:
        report["reconciliation"] = reconcile(stage, args.state)
    with open(os.path.join(args.out, "replay.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)

    m = report["measures"]
    print(f"series {key}\nreplay at {m['sha']}, window {m['window']}, budget {m['budget']}")
    print(f"tasks {m['tasks_folded']}, attempts {m['attempts_absorbed']} "
          f"({m['attempts_without_observation']} with no observation)")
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
    if "reconciliation" in report:
        print_reconciliation(report)
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
