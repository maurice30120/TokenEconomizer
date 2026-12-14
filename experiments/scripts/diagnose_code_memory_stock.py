"""Per-proposer-tick diagnosis of a Code Memory stock that stayed thin (#111).

#106 asks for an explicit diagnosis when a warm pilot yields almost no stock. This script answers
it from what a paid run left behind -- its rows, its saved Code Memory state and the proposer calls
it logged -- without a model call, a state write or a product change:

  * **the ticks**: for each proposer cycle, the sessions in the window, the observations and
    comments collected before and after retention, the digest the proposer was actually sent,
    and every candidate's outcome with the reason admission gave;
  * **the cards**: each admitted entry's contract checked against every attested attempt root in
    the order the harness ran them, so the task that first breaks it is named rather than
    inferred from the cutoff tree alone;
  * **the stale cards**: whether the saved digest retained an observation of the file's FINAL
    bytes at all -- the question #107's "signal d'écriture" guardrail turns on;
  * **the proposer tokens**: the raw vendor sum and the price-weighted sum the rows actually
    charged, kept apart so a change of basis is never reported as a discrepancy.

The fold itself is not reimplemented here: this script drives `experiments/scripts/
replay_vibe_digest.py` (the #95 replayer) and only adds what a tick-by-tick reading needs. It
captures each proposer prompt by installing a recording subclass of the replayer's own
`RecordedProposer` for the duration of the replay -- the same seam technique `_RetentionProbe`
uses -- so no second fold exists to drift from the first.

Usage:
    python experiments/scripts/diagnose_code_memory_stock.py \
        --series CORPUS/results/<bench>/code-memory-only/expressjs_s0 \
        --calls CORPUS/results/logs/optimizer_calls.jsonl \
        --state CORPUS/results/<bench>/code-memory-only/expressjs_s0/code_memory_state/<series>.json \
        --out /tmp/diagnose-111

Diagnostic only: nothing here writes into a run's directories and nothing is committed.
"""
import argparse
import glob
import hashlib
import json
import os
import sys

_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(_SCRIPTS))
for _path in (REPO, os.path.dirname(_SCRIPTS), _SCRIPTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import replay_vibe_digest as replay
from te_bench import former
from tokeneconomizer import pricing
from tokeneconomizer.code_memory.distiller import (COMMENTS_HEADER, DIGEST_HEADER,
                                                 EXCERPTS_HEADER, SIGNALS_HEADER)
from tokeneconomizer.code_memory.proof import verify_proof

# The digest sections a proposer prompt carries, in the order `_proposal_prompt` writes them.
_SECTIONS = ((DIGEST_HEADER, "sessions"), (EXCERPTS_HEADER, "excerpts"),
             (COMMENTS_HEADER, "comments"), (SIGNALS_HEADER, "counts"))


# ---- what the proposer was actually sent ---------------------------------------------------

def digest_view(prompt):
    """The digest a proposer read, parsed out of the prompt it was sent.

    This reads the material that went over the wire, not a reconstruction: the sections are the
    product's own headers and the payloads are the JSON it serialised. A prompt that does not
    carry all four sections is refused rather than read as an empty digest -- "the digest held
    nothing" and "the prompt is not a Code Memory prompt" are different findings, and only the
    first one is about the run.
    """
    spans, cursor = [], 0
    for header, key in _SECTIONS:
        try:
            at = prompt.index(header, cursor)
        except ValueError:
            raise ValueError(f"the prompt carries no {key!r} section: not a Code Memory digest")
        cursor = at + len(header)
        spans.append((at, cursor, key))
    view = {}
    for index, (_start, body, key) in enumerate(spans):
        end = spans[index + 1][0] if index + 1 < len(spans) else len(prompt)
        try:
            view[key] = json.loads(prompt[body:end].strip())
        except ValueError as exc:
            raise ValueError(f"the {key!r} section is not JSON: {exc}") from exc
    counts = view["counts"]
    view["counts"] = counts.get("counts", counts) if isinstance(counts, dict) else counts
    return view


class _CapturingProposer(replay.RecordedProposer):
    """The replayer's own proposer, keeping the prompt it was handed.

    `replay()` builds its proposer internally, so the class is installed on the module for the
    duration of one replay. What is captured is the exact string handed to the model -- the only
    honest answer to "what material was actually sent".
    """

    sent = []

    def __call__(self, prompt, model):
        self.sent.append({"task": self.task, "prompt": prompt})
        return super().__call__(prompt, model)


# ---- the contracts, over the tasks that followed -------------------------------------------

def contract_timeline(proofs, roots, since=None):
    """A card's contract checked against every attested root, in the order the harness ran them.

    `roots` is `(task, attempt, path)` per attested attempt root. Checking only the cutoff tree
    answers "is it valid now", which a card that broke at the very next task also answers Yes to
    when the tree is restored -- so the first break is reported, not just the last verdict.
    `since` drops the tasks that ran before the card existed: a contract cannot have been broken
    by a tree the entry was never admitted against.
    """
    timeline = []
    for task, attempt, root in roots:
        if since is not None and _task_number(task) < since:
            continue
        timeline.append({"task": task, "attempt": attempt,
                         "holds": all(verify_proof(root, proof) for proof in proofs)})
    broken = next((row for row in timeline if not row["holds"]), None)
    return {"timeline": timeline, "first_broken_at": broken,
            "holds_at_last": timeline[-1]["holds"] if timeline else None}


def _task_number(task):
    """The ordinal a `task-N` name carries, or -1 when it carries none."""
    tail = str(task).rsplit("-", 1)[-1]
    return int(tail) if tail.isdigit() else -1


# ---- the proposer tokens, on the basis that produced them ----------------------------------

def reconcile_proposer_tokens(calls, rows):
    """The proposer's tokens as the calls logged them, against what the rows charged.

    `optimizer_tokens` is `pricing.effective_tokens`: fresh-input equivalents, with cached
    re-reads at the model's own cache ratio and output at its output ratio. The raw vendor sum
    (`tokens_total`) is a different quantity and is smaller whenever output or cache is mixed in.
    Both are reported, so a published figure is reconciled on its real basis and never read as a
    contradiction when the two bases simply differ.
    """
    per = []
    for call in calls:
        usage = call.get("usage") or {}
        effective = pricing.effective_tokens(dict(usage, model=call.get("model"),
                                                  agent=call.get("agent")))
        per.append({"task": call.get("instance_id"), "raw": usage.get("tokens_total"),
                    "effective": round(effective, 3)})
    raw = sum(entry["raw"] or 0 for entry in per)
    effective = sum(entry["effective"] for entry in per)
    charged = sum((row.get("optimizer_tokens") or 0) for row in rows)
    return {"per_tick": per, "raw_total": raw, "effective_total": round(effective, 3),
            "charged_total": round(charged, 3),
            "reconciles": abs(effective - charged) < 0.01}


# ---- whether an attested observation of the final version existed --------------------------

def attested_versions(state):
    """`{path: {version: [refs]}}` of the observations a saved digest still retains."""
    out = {}
    for session in (state.get("digest") or {}).get("sessions") or []:
        for unit in session.get("units") or []:
            version = (unit.get("proof") or {}).get("sha256") or unit.get("version")
            if not version:
                continue
            out.setdefault(unit.get("path"), {}).setdefault(version, []).extend(unit.get("refs"))
    return out


def final_version_attested(versions, root, path):
    """Whether the digest retained an observation of exactly the bytes `root` holds now.

    `None` when the file is not there: a missing file is not an unobserved one.
    """
    try:
        with open(os.path.join(root, path), "rb") as fh:
            current = hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return None
    return current in (versions.get(path) or {})


# ---- wiring --------------------------------------------------------------------------------

def task_roots(series):
    """Every attested attempt root of the series, in the order the harness ran them."""
    roots = []
    for run_dir in replay.task_dirs(series):
        with open(os.path.join(run_dir, "row.json"), encoding="utf-8") as fh:
            row = json.load(fh)
        attested = former.field(row, "code_memory_attempts") or {}
        task = attested.get("task") or os.path.basename(run_dir).split("__")[3]
        for attempt in attested.get("attempts") or []:
            roots.append((task, f"attempt{attempt['index']}", attempt["root"]))
    return roots


def final_roots(roots):
    """The tree each task ENDED in: the last attempt the harness actually executed."""
    out = {}
    for task, _attempt, root in roots:
        out[task] = root
    return out


def cards_from(state):
    """The saved stock, with the proofs each entry stands on."""
    cards = []
    for fid, fact in (state.get("facts") or {}).items():
        spec = fact.get("spec") or {}
        proofs = [proof for proof in spec.get("proof") or () if isinstance(proof, dict)]
        cards.append({"id": fid, "claim": spec.get("claim"),
                      "promoted_at": (fact.get("life") or {}).get("promoted_at"),
                      "paths": sorted({proof.get("path") for proof in proofs if proof.get("path")}),
                      "proofs": proofs})
    return cards


def ref_paths(view):
    """The file each Digest Ref the proposer was shown names: `{ref: path}` from the excerpts.

    A refusal is only readable once its refs are resolved: `stale-proof` on a composition root
    that every task rewrites and `stale-proof` on a file that never moved are different findings.
    """
    out = {}
    for entry in view.get("excerpts") or []:
        for ref in entry.get("refs") or []:
            out[ref] = entry.get("path")
    return out


def candidate_paths(view, sources):
    """The files one candidate cited, resolved against the digest it was shown."""
    known = ref_paths(view)
    return sorted({path for path in (known.get(ref) for ref in sources or ()) if path})


def catalogue_before_tick(stock, now):
    """The entries the proposer could list at a tick, as `{id: promoted_at}` filtered by `now`.

    Strictly before: a cycle's own admissions land after the prompt is built, so the card a tick
    admits is never in the catalogue that tick read. Reading the post-tick stock instead would
    credit every tick with Code Memory it could not have used.
    """
    return sorted(fid for fid, promoted in stock.items() if promoted < now)


def attempt_index(series):
    """`{attempt id: (run_dir, attempt)}` for every attested attempt of the series."""
    out = {}
    for run_dir in replay.task_dirs(series):
        with open(os.path.join(run_dir, "row.json"), encoding="utf-8") as fh:
            row = json.load(fh)
        for attempt in ((former.field(row, "code_memory_attempts") or {}).get("attempts")
                        or []):
            out[attempt["id"]] = (run_dir, attempt)
    return out


def attempt_pressure(entry):
    """One attempt's pre- and post-retention pressure, comments included.

    The replay's `_RetentionProbe` measures exactly what `_retain` was handed, so the "before"
    column is the material the session collected and the "after" column is what survived -- the
    two halves the #111 tick table needs, measured by the one implementation that decides it.
    """
    run_dir, attempt = entry
    with replay._RetentionProbe() as probe:
        unit = replay.session_unit(os.path.join(run_dir, attempt["transcript"]),
                                   attempt["root"], attempt["id"], host="vibe",
                                   scope=replay.Scope(None, (attempt["root"],)))
    pre = replay._last_consolidated_pre_retain(probe, unit) or {
        "observations": 0, "chars": 0, "comments": 0, "comment_chars": 0}
    kept = unit["units"] if unit else []
    return {"observations": pre["observations"], "chars": pre["chars"],
            "comments": pre["comments"], "comment_chars": pre["comment_chars"],
            "kept_observations": len(kept),
            "kept_comments": sum(len(u.get("comments") or ()) for u in kept),
            "kept_comment_chars": sum(len(c["text"]) for u in kept
                                      for c in (u.get("comments") or ()))}


def _tick_rows(cycles, sent, attempts, proofs_of, stock, pressure):
    """One row per proposer cycle: the window, its pressure, the material sent, the catalogue.

    `stock` is `{card id: now the entry was promoted}`, and a tick's catalogue is the stock as it
    stood BEFORE that tick: an entry the cycle itself admitted was not in `facts` when the prompt
    was built, so it cannot have been listed to the proposer that admitted it.
    """
    prompts = {entry["task"]: entry["prompt"] for entry in sent}
    by_id = {row["attempt"]: row for row in attempts}
    ticks = []
    for cycle in cycles:
        if not cycle.get("tick"):
            continue
        prompt = prompts.get(cycle["task"])
        tick_view = digest_view(prompt) if prompt else None
        window = [session.rsplit("/", 1)[0] for session in cycle.get("digest_sessions") or []]
        rows = [by_id[session] for session in window if session in by_id]
        ticks.append({
            "task": cycle["task"],
            "now": cycle.get("now"),
            "sessions": window,
            "prompt_chars": cycle.get("prompt_chars"),
            "view": tick_view,
            "before_retention": {
                "observations": sum(row["pre_retain_observations"] for row in rows),
                "chars": sum(row["pre_retain_chars"] for row in rows),
                "comments": sum(pressure.get(session, {}).get("comments", 0)
                                for session in window),
                "comment_chars": sum(pressure.get(session, {}).get("comment_chars", 0)
                                     for session in window),
            },
            "after_retention": {
                "observations": sum(row["observations"] for row in rows),
                "chars": sum(row["chars"] for row in rows),
                "comments": sum(pressure.get(session, {}).get("kept_comments", 0)
                                for session in window),
                "comment_chars": sum(pressure.get(session, {}).get("kept_comment_chars", 0)
                                     for session in window),
            },
            "discarded_observations": sum(row["discarded_observations"] for row in rows),
            "over_budget_sessions": [row["attempt"] for row in rows if row["over_budget"]],
            "candidates": [dict(candidate,
                                paths=candidate_paths(tick_view, candidate.get("sources")))
                           for candidate in cycle.get("verdicts") or ()],
            "admitted_here": cycle.get("admitted_here"),
            "rejected": cycle.get("rejected") or {},
            "facts_total": cycle.get("facts_total"),
            "stock_before_tick": catalogue_before_tick(stock, cycle.get("now") or 0),
        })
    return ticks


def diagnose(series, calls_path, state_path, snapshot=None):
    """The whole reading, as one JSON-serialisable dict. No model call, no write."""
    replies = replay.recorded_replies(calls_path)
    _CapturingProposer.sent = []
    original = replay.RecordedProposer
    replay.RecordedProposer = _CapturingProposer
    try:
        stage, units, cycles, key = replay.replay(series, replies)
    finally:
        replay.RecordedProposer = original
    with open(calls_path, encoding="utf-8") as fh:
        calls = [json.loads(line) for line in fh if line.strip()]
    with open(state_path, encoding="utf-8") as fh:
        state = json.load(fh)
    stream = sorted(glob.glob(os.path.join(series, "_streams", "*.jsonl")))
    if not stream:
        raise SystemExit(f"no stream rows under {series}/_streams: the corpus cannot reconcile")
    with open(stream[0], encoding="utf-8") as fh:
        rows = [json.loads(line) for line in fh if line.strip()]

    # The optimizer log is shared by every cell of the corpus: keep this series' own calls.
    tail = "/" + os.path.basename(os.path.normpath(series))
    causal = [call for call in calls if str(call.get("cell") or "").endswith(tail)]
    roots = task_roots(series)
    ended = final_roots(roots)
    cutoff = snapshot or (roots[-1][2] if roots else None)
    versions = attested_versions(state)
    cards = cards_from(state)
    proofs_of = {card["id"]: card["proofs"] for card in cards}
    promoted = {card["id"]: card["promoted_at"] or 0 for card in cards}
    for card in cards:
        card["contract"] = contract_timeline(card["proofs"], roots,
                                             since=_task_number(f"task-{card['promoted_at']}"))
        card["final_version_attested"] = {
            path: final_version_attested(versions, cutoff, path) for path in card["paths"]}
    index = attempt_index(series)
    pressure = {attempt_id: attempt_pressure(entry) for attempt_id, entry in index.items()}
    for row in units:
        got = pressure.get(row["attempt"], {}).get("kept_observations")
        if got is not None and got != row["observations"]:
            raise SystemExit(f"{row['attempt']}: probe kept {got} observations, replay "
                             f"reported {row['observations']}; the two folds disagree")
    ticks = _tick_rows(cycles, _CapturingProposer.sent, units, proofs_of, promoted, pressure)
    for tick in ticks:
        root = ended.get(tick["task"])
        tick["workspace"] = root
        tick["catalogue"] = (None if root is None else
                             [fid for fid in tick["stock_before_tick"]
                              if all(verify_proof(root, proof) for proof in proofs_of[fid])])
    return {"series": key, "cutoff": cutoff,
            "measures": replay.measures(units, cycles, stage),
            "tokens": reconcile_proposer_tokens(causal, rows),
            "ticks": ticks,
            "cards": [{k: v for k, v in card.items() if k != "proofs"} for card in cards]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--series", required=True, help="the cell the run wrote, e.g. .../expressjs_s0")
    ap.add_argument("--calls", required=True, help="the run's optimizer_calls.jsonl")
    ap.add_argument("--state", required=True, help="the series' saved code_memory_state file")
    ap.add_argument("--snapshot", help="the attested tree at the cutoff (default: last attempt root)")
    ap.add_argument("--out", required=True, help="where diagnosis.json goes")
    args = ap.parse_args()

    report = diagnose(args.series, args.calls, args.state, snapshot=args.snapshot)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "diagnosis.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)
    _print(report)
    print(f"-> {args.out}")


def _print(report):
    m, tokens = report["measures"], report["tokens"]
    print(f"series {report['series'][:24]}  ticks {m['ticks']}  candidates {m['candidates_parsed']}"
          f"  admitted {m['admitted_total']}  refusals {m['refusals']}")
    print(f"retention: {m['sessions_over_budget']}/{m['attempts_absorbed']} sessions over budget,"
          f" {m['discarded_observations']} observations dropped, largest "
          f"{m['largest_session_chars']} chars (headroom {m['budget_headroom']})")
    print(f"proposer tokens: raw {tokens['raw_total']} -> charged {tokens['charged_total']}"
          f" on the effective basis ('reconciles: {tokens['reconciles']}')")
    for tick in report["ticks"]:
        view = tick["view"] or {}
        print(f"\n  TICK {tick['task']}: {len(tick['sessions'])} sessions, prompt "
              f"{tick['prompt_chars']} chars, catalogue {len(tick['catalogue'] or [])} cards")
        print(f"    before retention {tick['before_retention']['observations']} obs / "
              f"{tick['before_retention']['chars']} chars -> after "
              f"{tick['after_retention']['observations']} obs / "
              f"{tick['after_retention']['chars']} chars "
              f"({tick['discarded_observations']} dropped)")
        print(f"    sent: {len(view.get('excerpts') or [])} catalogue entries, "
              f"{len(view.get('comments') or [])} comments, counts {view.get('counts')}")
        for candidate in tick["candidates"]:
            print(f"    - {candidate.get('id')}: {candidate.get('reason')}")
    print("\ncards:")
    for card in report["cards"]:
        broken = card["contract"]["first_broken_at"]
        print(f"  {card['id'][:12]} on {', '.join(card['paths'])}: "
              f"{'holds to the cutoff' if not broken else 'breaks at ' + broken['task']}"
              f"; final version attested: {card['final_version_attested']}")


if __name__ == "__main__":
    main()
