"""Offline replay of the Code Memory comment budget (#49), on a recorded series.

Ticket #49 asks whether the characters a **Code Memory Comment** costs should be charged against the
same 16 000-character budget as the code observations. Its maintainer decision of 2026-12-01
answers that with a measurement rather than a design: reproduce on the current branch, separate an
overflow the observations alone cause from one the comments cause, and change nothing product-side
until the gain is shown. This replay does the reproduction on a paid run's leftovers -- its rows,
its per-attempt native exports, its attested roots -- with no model called, no state written and no
product code touched.

It folds the corpus through `replay_vibe_digest`, whose own probe captures the consolidated
observations `session_unit` hands to `_retain` for every attempt. On those SAME units it compares
three retention variants: `current`, the product's `_retain` itself; `code-first`, the single
`BUDGET` spent on the observations first and on whole comments afterwards; and `independent`,
`BUDGET` for the observations plus a separate allowance for the comments. Nothing else changes:
the fold, the cadence, admission, the attested roots and the eight-session window are the ones the
recorded run used, and retention only ever SELECTS from what the fold produced.

The window diagnostic uses only the native session fold, the recorded cadence and
the two proposed caps. It renders a fixed empty stock, with no reply or admission.
The older --series mode remains a historical diagnostic only.

Usage:
    python experiments/scripts/replay_comment_budget.py \
        --series CORPUS/results/<bench>/code-memory-only/<repo>_s0 \
        --calls CORPUS/results/logs/optimizer_calls.jsonl \
        --state CORPUS/results/<bench>/code-memory-only/<repo>_s0/code_memory_state/<series>.json \
        --out /tmp/replay-49

Writes `comment_budget.json` and prints the comparison. Diagnostic only: nothing is committed, and
the corpus is only ever read.
"""
import argparse
from collections import Counter
import json
import math
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import replay_vibe_digest as replay
import replay_digest_variants as corpus
from tokeneconomizer.code_memory import capture
from tokeneconomizer.code_memory.stage import CodeMemory
from tokeneconomizer.code_memory.proof import verify_proof
from tokeneconomizer.code_memory.digest import _version, session_unit
from tokeneconomizer.code_memory.digest import (BUDGET, SESSIONS, _comments, _retain, citable,
                                              unit_chars)

VARIANTS = ("current", "code-first", "independent")
CAP_STEP = 1_000                   # an allowance is proposed rounded up to this many characters
COMPARISON_CAPS = (4_000, 8_000)   # #49's hypotheses: compared, never validated
RECOVERED = ("observations", "refs", "comments", "comment_chars", "relations")


def observation_chars(unit):
    """What one observation costs the budget once its comments are charged elsewhere: the
    product's own `unit_chars` on the same unit carrying none, so the split between code and
    comment is the product's accounting and never a second formula."""
    return unit_chars({key: value for key, value in unit.items() if key != "comments"})


def comment_chars(unit):
    """What the comments one observation carries cost: the length of each text, which is the whole
    of what a comment's characters are."""
    return sum(len(comment["text"]) for comment in unit.get("comments") or ())


def _observations(units):
    """The observations a session keeps, by `_retain`'s own rule asked of the observations alone:
    the first ones in read order while their characters fit `BUDGET`, and the first one that would
    not fit ends retention for the rest of the session. Same order, same comparison, same break as
    `_retain` -- only `observation_chars` is charged -- so a comment can no longer end retention.
    It returns the kept units and the characters they used.
    """
    kept, used = [], 0
    for unit in units:
        size = observation_chars(unit)
        if used + size > BUDGET:
            break
        used += size
        kept.append(unit)
    return kept, used


def _comments_in_order(units):
    """Every comment the consolidated observations carry, in the order the session met them: unit
    by unit in read order, and inside a unit in the order its replies followed one another."""
    return [comment for unit in units for comment in unit.get("comments") or ()]


def _with_comments(units, kept, allowance):
    """The observations kept, each carrying the whole comments that fit `allowance` characters, in
    their own order and with only the refs of the observations retained.

    A comment is about the reads one call series returned, not about the last of them, so a comment
    whose carrying observation was dropped is still kept when a retained observation carries
    another of its refs: it travels to that observation, because the series -- not the read the
    budget happened to drop -- is what it explains. A comment that does not fit is dropped whole,
    and the next one is tried: it is never cut, and never shown without a citable ref of its own.
    """
    owners = {ref: unit for unit in kept if citable(unit) for ref in unit["refs"]}
    mine = {id(unit): [] for unit in kept}
    used, charged = 0, set()
    for unit in units:
        for comment in unit.get("comments") or ():
            refs = [ref for ref in comment["refs"] if ref in owners]
            if not refs:
                continue
            size = 0 if comment["text"] in charged else len(comment["text"])
            if used + size > allowance:
                continue
            used += size
            charged.add(comment["text"])
            mine[id(owners[refs[0]])].append(dict(comment, refs=refs))
    return [dict(unit, comments=mine[id(unit)]) for unit in kept]


def retained(units, variant, comment_cap=None):
    """The units one session keeps under one retention variant, from the same consolidated
    observations.

    `current` is the product's own `_retain`, so the control IS today's behaviour rather than a
    re-implementation of it. `code-first` keeps the one `BUDGET`: the citable observations first,
    then the whole comments the balance still holds, so the session never passes 16 000 characters
    and no comment can evict an observation. `independent` keeps `BUDGET` for the observations
    exactly as it is -- never enlarged -- and charges the comments against `comment_cap`, so a
    session passes 16 000 by at most that allowance. A cap is what `independent` means, so it
    raises rather than guessing one.
    """
    if variant == "current":
        return _retain(units)
    observations, used = _observations(units)
    if variant == "code-first":
        return _with_comments(units, observations, BUDGET - used)
    if variant == "independent":
        if comment_cap is None:
            raise ValueError("the independent variant needs the comment cap it is tested with")
        return _with_comments(units, observations, comment_cap)
    raise ValueError(f"unknown retention variant {variant!r}")


def figures(session, kept, deduplicate=False):
    """One variant's figures for one session, in the vocabulary the replay already uses: the
    observations and refs it keeps, the comments the digest shows with their characters and
    occurrences, the relations -- a comment's refs -- it preserves, and `chars`, what the variant
    charges the session.

    The comments are shaped by the product's own `_comments`, so a duplicate stays one entry with
    its occurrences and its provenance, a comment about no shown observation is left out, and every
    ref it keeps resolves against a retained citable observation. `comment_refs` says which, in
    their order.
    """
    shadow = dict(session, units=kept)
    shown = [(shadow, unit) for unit in kept if citable(unit)]
    comments = _comments([shadow], shown)
    charge = (sum(map(observation_chars, kept)) + sum(len(c["text"]) for c in comments)
              if deduplicate else sum(map(unit_chars, kept)))
    return {"observations": len(kept), "citable": len(shown),
            "refs": sum(len(unit["refs"]) for _session, unit in shown),
            "comments": len(comments),
            "comment_chars": sum(len(entry["text"]) for entry in comments),
            "comment_occurrences": sum(entry["occurrences"] for entry in comments),
            "comment_refs": [ref for entry in comments for ref in entry["refs"]],
            "chars": charge}


def pressure(units):
    """What pushes one session over its budget: the characters its observations alone cost, the
    characters its comments cost, and which of the two crossed `BUDGET`.

    Either source of pressure can coexist with a recoverable prefix. Measure
    differences directly, even when observations alone overflow.
    """
    observations = sum(observation_chars(unit) for unit in units)
    comments = sum(comment_chars(unit) for unit in units)
    return {"observations": observations, "comments": comments,
            "over_on_observations_alone": observations > BUDGET,
            "over_only_with_comments": observations <= BUDGET < observations + comments}


def compare(session, units, caps=()):
    """One session's consolidated observations under the three retention variants, on the same
    units: the control as the product retains them, the code-first witness under the single
    budget, and the independent witness once per comment allowance tested."""
    return {"current": figures(session, retained(units, "current")),
            "code-first": figures(session, retained(units, "code-first"), True),
            "independent": {cap: figures(session, retained(units, "independent", cap), True)
                            for cap in caps}}


def _rank(ordered, share):
    """The nearest-rank percentile of an already ordered sample: the smallest measured value at or
    above `share` of it, so every figure is a length the corpus holds and none is interpolated."""
    rank = max(1, math.ceil(share * len(ordered)))
    return ordered[min(rank, len(ordered)) - 1]


def _shape(values):
    """Median, p95 and maximum of measured lengths; `None` -- printed N/A -- when nothing was
    measured, because a median of no measurement is not 0 characters."""
    if not values:
        return {"count": 0, "median": None, "p95": None, "max": None}
    ordered = sorted(values)
    return {"count": len(ordered), "median": _rank(ordered, 0.5), "p95": _rank(ordered, 0.95),
            "max": ordered[-1]}


def measure_comment_lengths(sessions):
    """What the corpus says about a comment's length, measured BEFORE any truncation.

    `sessions` is one consolidated unit list per absorbed session. The figures are the individual
    comment lengths, the cumulative volume one session carries, and that volume once an identical
    text counts once -- separately in each session. The corpus-wide total counts each text once.
    A session that recorded no comment contributes a measured 0 to the
    per-session figures (it exists and holds none), while the length statistics are `None` when no
    session holds any: those would be a shape invented for no measurement, and are printed N/A.
    """
    lengths, per_session, deduplicated = [], [], []
    counted = set()
    for units in sessions:
        texts = [comment["text"] for comment in _comments_in_order(units)]
        lengths += [len(text) for text in texts]
        per_session.append(sum(len(text) for text in texts))
        deduplicated.append(sum(map(len, set(texts))))
        counted.update(texts)
    duplicates = len(lengths) - len(counted)
    return {"sessions": len(sessions),
            "sessions_with_comments": sum(1 for value in per_session if value),
            "comments": len(lengths), "duplicates": duplicates,
            "total_chars": sum(lengths), "deduplicated_chars": sum(map(len, counted)),
            "length": _shape(lengths),
            "per_session": _shape(per_session),
            "deduplicated_per_session": _shape(deduplicated)}


def proposed_cap(measurement):
    """The comment allowance the measurements support: the largest deduplicated per-session comment
    volume the corpus holds, rounded up to the next `CAP_STEP` characters. It is a floor under
    "generous", never a validated value -- a corpus whose largest session holds far less than
    4 000 characters cannot say whether 4 000 would be generous or tight, only that nothing in it
    reaches either. `None` when no session holds a comment: a cap cannot be proposed from nothing.
    """
    top = measurement["deduplicated_per_session"]["max"]
    if not top:
        return None
    return max(CAP_STEP, -(-top // CAP_STEP) * CAP_STEP)


def _unique(values):
    """The values in the order given, each once."""
    out = []
    for value in values:
        if value not in out:
            out.append(value)
    return out


class _Recorder(replay._RetentionProbe):
    """The sibling replay's probe, keeping the consolidated observations it captures.

    The fold therefore runs exactly as `replay_vibe_digest.replay` folds it -- same order, same
    cadence, same admissions, same reconciliation -- and every attempt's pre-retention units are
    still available afterwards, which is what lets the three variants see identical inputs.
    """

    def __init__(self, log):
        super().__init__()
        self.log = log

    def __exit__(self, exc_type, exc, tb):
        if self.consolidated:
            self.log.append(self.consolidated[-1])
        return super().__exit__(exc_type, exc, tb)


def fold(series, replies):
    """Fold the series with the product's retention, recording what `_retain` was handed: the
    `(stage, units, cycles, key)` the sibling replay returns, plus one consolidated unit list per
    attempt, in the order the attempts were absorbed."""
    log = []
    original = replay._RetentionProbe
    replay._RetentionProbe = lambda: _Recorder(log)
    try:
        stage, units, cycles, key = replay.replay(series, replies)
    finally:
        replay._RetentionProbe = original
    if len(log) != len(units):
        raise RuntimeError(f"{len(log)} consolidations recorded for {len(units)} absorbed "
                           f"attempts: the probe did not see one per attempt")
    return stage, units, cycles, key, log


def _differs(left, right):
    """Whether one variant kept something else than another for one session: the observations and
    refs it retains, and the comments and relations it shows. A variant whose gains and losses
    cancel counts as a difference too, so a table of totals is never read as per-session truth."""
    keys = ("observations", "refs", "comments", "comment_chars", "comment_refs")
    return any(left[key] != right[key] for key in keys)


def _totals(rows):
    """What one variant kept over every attempt of the corpus."""
    totals = {key: sum(row[key] for row in rows)
              for key in ("observations", "refs", "comments", "comment_chars", "chars")}
    totals["relations"] = sum(len(row["comment_refs"]) for row in rows)
    return totals


def measures(rows, cycles, comment_caps, measurement):
    """What this corpus can and cannot say about #49's variants."""
    variants = {"current": _totals([row["variants"]["current"] for row in rows]),
                "code-first": _totals([row["variants"]["code-first"] for row in rows]),
                "independent": {str(cap): _totals([row["variants"]["independent"][str(cap)]
                                                   for row in rows])
                                for cap in comment_caps}}
    today = variants["current"]

    def _recovered(totals):
        return {key: totals[key] - today[key] for key in RECOVERED}

    refusals = {}
    for cycle in cycles:
        if cycle["tick"]:
            for key, value in (cycle["rejected"] or {}).items():
                refusals[key] = refusals.get(key, 0) + value
    return {
        "window": SESSIONS, "budget": BUDGET,
        "attempts": len(rows),
        "attempts_with_no_observation": sum(1 for row in rows
                                            if not row["pressure"]["observations"]),
        "sessions_over_budget": sum(1 for row in rows
                                    if row["pressure"]["observations"]
                                    + row["pressure"]["comments"] > BUDGET),
        "over_on_observations_alone": sum(1 for row in rows
                                         if row["pressure"]["over_on_observations_alone"]),
        "over_only_with_comments": sum(1 for row in rows
                                      if row["pressure"]["over_only_with_comments"]),
        "sessions_with_a_difference": {
            "code-first": sum(1 for row in rows
                              if _differs(row["variants"]["code-first"],
                                          row["variants"]["current"])),
            "independent": {str(cap): sum(1 for row in rows
                                          if _differs(row["variants"]["independent"][str(cap)],
                                                      row["variants"]["current"]))
                            for cap in comment_caps}},
        "variants": variants,
        "recovered": {"code-first": _recovered(variants["code-first"]),
                      "independent": {cap: _recovered(totals)
                                      for cap, totals in variants["independent"].items()}},
        # The control must be the product's own output: anything else and the comparison is of two
        # experiment-side functions, which would say nothing about today.
        "control_differs_from_the_product": sum(1 for row in rows
                                               if not row["control_matches_product"]),
        "comment_measurement": measurement,
        "refusals": dict(sorted(refusals.items())),
        "refusals_out_of_digest": refusals.get("out-of-digest", 0),
        "ticks": sum(1 for cycle in cycles if cycle["tick"]),
    }


def _figure(value):
    """A measured figure, or `N/A` where the corpus cannot establish one -- never a 0 that would
    read as a measurement."""
    return "N/A" if value is None else value


def _cells(m):
    """Each variant's totals, beside what it recovered over today, in printing order."""
    out = [("code-first", "one budget", m["variants"]["code-first"],
            m["recovered"]["code-first"])]
    out += [("independent", f"cap {cap}", totals, m["recovered"]["independent"][cap])
            for cap, totals in m["variants"]["independent"].items()]
    return out


def _print(series, m, caps):
    measure = m["comment_measurement"]
    length, per_session = measure["length"], measure["per_session"]
    print(f"series {series}\ncomment budget replay at {replay._sha()}, window {m['window']}, "
          f"budget {m['budget']} characters per session")
    print(f"attempts {m['attempts']} ({m['attempts_with_no_observation']} with no observation)")
    print(f"comments before any truncation: {measure['comments']} in "
          f"{measure['sessions_with_comments']}/{measure['sessions']} sessions, "
          f"{measure['total_chars']} chars ({measure['deduplicated_chars']} after deduplication, "
          f"{measure['duplicates']} repeats)")
    print(f"  per comment  median {_figure(length['median'])}, p95 {_figure(length['p95'])}, "
          f"max {_figure(length['max'])}")
    print(f"  per session  median {_figure(per_session['median'])}, "
          f"p95 {_figure(per_session['p95'])}, max {_figure(per_session['max'])} "
          f"(deduplicated max {_figure(measure['deduplicated_per_session']['max'])})")
    proposed = caps["proposed"]
    print("proposed cap " + (str(proposed) if proposed is not None else
                             "N/A (no session holds a comment to size one on)")
          + f", compared with {list(caps['compared'])} (hypotheses of #49, not validated)")
    print(f"sessions over budget {m['sessions_over_budget']}: "
          f"{m['over_on_observations_alone']} on their observations alone, "
          f"{m['over_only_with_comments']} only because of their comments")
    today = m["variants"]["current"]
    print(f"current      observations {today['observations']}, refs {today['refs']}, "
          f"comments {today['comments']}, comment chars {today['comment_chars']}, "
          f"relations {today['relations']}, charged characters {today['chars']}")
    for name, label, totals, gain in _cells(m):
        print(f"{name:12} {label:10} observations {totals['observations']} "
              f"({gain['observations']:+d}), refs {totals['refs']} ({gain['refs']:+d}), "
              f"comments {totals['comments']} ({gain['comments']:+d}), "
              f"comment chars {totals['comment_chars']} ({gain['comment_chars']:+d}), "
              f"relations {totals['relations']} ({gain['relations']:+d}), "
              f"charged characters {totals['chars']}")
    differs = m["sessions_with_a_difference"]
    print(f"sessions where a variant keeps anything else: code-first "
          f"{differs['code-first']}/{m['attempts']}, independent "
          + ", ".join(f"cap {cap} {count}/{m['attempts']}"
                      for cap, count in differs["independent"].items()))
    print(f"ticks {m['ticks']}, refusals {m['refusals']} "
          f"({m['refusals_out_of_digest']} out-of-digest)")
    print(f"control differs from the product in {m['control_differs_from_the_product']} attempts")


def _window(stage, roots):
    """Count what the native catalogue renders, verifying each citation at its own origin."""
    digest = stage.digest
    view = digest.view()
    items = {
        "observations": {(u["path"], _version(u)) for s in digest.sessions
                         for u in s["units"] if citable(u)},
        "refs": {r for e in view["excerpts"] for r in e["refs"]},
        "comments": {e["text"] for e in view["comments"]},
        "relations": {(e["text"], r) for e in view["comments"] for r in e["refs"]},
    }
    proofs = Counter()
    for session in digest.sessions:
        root = roots[session["session"]]
        for unit in session["units"]:
            symbols = corpus.unit_symbols(unit, unit.get("origin") or root)
            for ref in unit["refs"]:
                if ref not in items["refs"]:
                    continue
                if not symbols:
                    proofs["no-symbol"] += 1
                for symbol in symbols:
                    proof, _, origin, reason = digest.evidence({"ref": ref, "symbol": symbol}, root)
                    if reason is None:
                        proof.pop("observed", None)  # provenance, as in native admission
                        reason = "valid" if verify_proof(origin, proof) else "stale-proof"
                    proofs[reason] += 1
    return items, {"prompt_chars": len(stage._proposal_prompt()), "proofs": dict(proofs),
                   "kept": {k: len(v) for k, v in items.items()}}


def _difference(left, right):
    delta = {k: len(v - right[k]) for k, v in left.items()}
    delta["refs"] = sorted(left["refs"] - right["refs"])
    return delta


def compare_windows(lines, host, every):
    """Replay once, branching only at retention. Render with a fixed empty stock.

    A window is rendered where the product would ask the proposer, not every `every` tasks: the
    ticks come from `proposal_ticks`, the same rule the digest replay folds with, so one cadence
    has one owner.
    """
    if every < 1:
        raise ValueError("positive proposal cadence required")
    stages = {name: CodeMemory("comments", runner=None, model="replay")
              for name in ("current", "code-first", "4000", "8000")}
    ticks = corpus.proposal_ticks(lines, every)
    roots, inputs, cycles = {}, [], []
    for index, line in enumerate(lines):
        for attempt in line["attempts"]:
            root, iid = attempt["root"], attempt["id"]
            path = os.path.join(line["run_dir"], attempt["transcript"])
            captures = attempt.get("captures")
            present = os.path.isdir(path) if attempt.get("native") else os.path.isfile(path)
            if not attempt["transcript"] or not present or not os.path.isdir(root):
                raise ValueError(f"{iid}: missing transcript or checkout")
            if host == "vibe" and (not captures or not capture.load(captures)):
                raise ValueError(f"{iid}: missing captures")
            with replay._RetentionProbe() as probe:
                session = session_unit(path, root, iid, host=host, captures=captures)
            if session is None:
                continue
            units, = probe.consolidated
            inputs.append(units)
            roots[iid] = root
            for name, stage in stages.items():
                kept = (retained(units, "independent", int(name)) if name.isdigit()
                        else retained(units, name))
                if name == "current" and kept != session["units"]:
                    raise ValueError("control diverges from native retention")
                stage.digest.absorb(dict(session, units=kept))
        if index not in ticks:
            continue
        row = {"task": line["task"], "cold_start": not cycles}
        control, row["current"] = _window(stages["current"], roots)
        for name, stage in stages.items():
            if name != "current":
                items, stats = _window(stage, roots)
                row[name] = dict(stats, gained=_difference(items, control),
                                 lost=_difference(control, items))
        cycles.append(row)
    if not inputs:
        raise ValueError("no recorded session")
    return {"every": every, "cycles": cycles, "measurement": measure_comment_lengths(inputs),
            "pressure": [pressure(units) for units in inputs]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    inputs = ap.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--fixtures")
    inputs.add_argument("--manifest")
    ap.add_argument("--artifacts", help="private #217 series directory for this manifest")
    ap.add_argument("--run")
    ap.add_argument("--root")
    ap.set_defaults(workdir=None)
    inputs.add_argument("--series", help="the cell the run wrote, e.g. .../expressjs_s0")
    ap.add_argument("--calls", help="the run's optimizer_calls.jsonl")
    ap.add_argument("--state", help="the series' saved code_memory_state file, to reconcile against")
    ap.add_argument("--out", required=True, help="where comment_budget.json goes")
    ap.add_argument("--cap", type=int, action="append", default=None,
                    help="a comment allowance to compare independently (repeatable); the measured "
                         "one and #49's 4000 and 8000 are compared when omitted")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    if not args.series:
        lines, source, host = corpus.load_corpus(args)
        every = 1 if args.fixtures else source["every"]
        report = compare_windows(lines, host, every)
        report["source"] = {k: v for k, v in source.items() if k != "workdir"}
        with open(os.path.join(args.out, "comment_windows.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
        return
    if not args.calls:
        ap.error("--series requires --calls")
    stage, units, cycles, key, log = fold(args.series, replay.recorded_replies(args.calls))
    measurement = measure_comment_lengths(log)
    proposed = proposed_cap(measurement)
    compared = list(args.cap if args.cap else COMPARISON_CAPS)
    caps = _unique(([proposed] if proposed is not None else []) + compared)

    rows = []
    for absorbed, consolidated in zip(units, log):
        session = {"id": absorbed["attempt"] + "/0", "session": absorbed["attempt"]}
        variants = compare(session, consolidated, caps)
        rows.append({"attempt": absorbed["attempt"], "pressure": pressure(consolidated),
                     "variants": {"current": variants["current"],
                                  "code-first": variants["code-first"],
                                  "independent": {str(cap): variants["independent"][cap]
                                                  for cap in caps}},
                     # The control is the product's own `_retain`, so its figures are the attempt
                     # row's: anything else and this replay is not comparing against today.
                     "control_matches_product": (
                         variants["current"]["observations"] == absorbed["observations"]
                         and variants["current"]["chars"] == absorbed["chars"])})

    report = {"series": key, "corpus": os.path.abspath(args.series),
              "caps": {"proposed": proposed, "compared": compared, "tested": caps},
              "measurement": measurement, "attempts": rows,
              "measures": measures(rows, cycles, caps, measurement)}
    if args.state:
        report["reconciliation"] = replay.reconcile(stage, args.state)
    with open(os.path.join(args.out, "comment_budget.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=1)

    _print(key, report["measures"], report["caps"])
    if report["measures"]["control_differs_from_the_product"]:
        raise RuntimeError("the control is not the product's retention: the comparison is void")
    replay.print_reconciliation(report)
    print(f"-> {args.out}")


if __name__ == "__main__":
    main()
