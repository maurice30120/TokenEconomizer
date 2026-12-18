"""The refusals behind a Code Memory run that kept no proposer journal (#107 follow-up).

#113 found that seeds 1-2 of the expressjs Code Memory arm admitted none of the 23 candidates they
proposed, and #107's maintainer asked the next question: were those refused cards true in the tree
the task ended in? Answering it needs the candidates, and the run did not keep them -- the campaign
stream records refusals as counts (`code_memory.ledger.per_task.refusals`), and
`logs/optimizer_calls.jsonl` stopped before these runs. The digest saved in `code_memory_state/` does
not help either: `Digest.absorb` keeps the newest `SESSIONS`, so the state holds tasks 12-16 only
and ticks 4 and 9 have no recorded input left.

What DOES survive is everything the fold reads: the rows, the per-attempt transcripts and the
attested roots. This script re-folds them through the Code Memory stage in the order the harness ran
them -- replaying `experiments/scripts/replay_vibe_digest.py` (#95), whose reconciliation proves the
fold against the saved state -- and answers the proposer ticks with a proposer of its choosing:

  * `--dry-run` (the default) answers every tick with an empty batch. It calls no model, writes
    nothing into a run dir, and reports the six prompts the ticks would send, the refusals the
    stream recorded, and what a real replay of them costs. That is the figure to approve first.
  * `--live` answers them with one paid call per tick on the lane's own model, then checks every
    refused candidate's contract against the seed's FINAL tree (`ws-attempt*` of task 16) and
    prints the table.

The distinction that matters, and that no flag can remove: a replayed tick ASKS THE MODEL AGAIN. Its
candidates are cards refused under the same conditions, never the 23 cards the run actually refused.
The counts are the anchor -- a faithful replay of the fold reproduces the tick cadence, and a tick
proposing a different number of candidates is a finding about the fold, not about the model.

Usage:
    # what it would cost, with no call at all
    python experiments/scripts/diagnose_code_memory_refusals.py \\
        --series CORPUS/results/<bench>/code-memory-only/expressjs_s1 \\
        --out /tmp/refusals-s1

    # the table, after the estimate has been approved
    python experiments/scripts/diagnose_code_memory_refusals.py \\
        --series CORPUS/results/<bench>/code-memory-only/expressjs_s1 \\
        --out /tmp/refusals-s1 --live

Diagnostic only: nothing here writes into a run's directories and nothing is committed.
"""
import argparse
import copy
import json
import os
import sys
import tempfile

_SCRIPTS = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_SCRIPTS)
REPO = os.path.dirname(_EXPERIMENTS)
# `te_harness` is the transport the live proposer borrows, and it is a sibling of `scripts/`, not
# of the repo root: without `experiments/` on the path the import fails INSIDE the proposer call,
# where the fold's own fail-open swallows it -- the run then reports zero ticks and zero spend
# while having asked nothing, which reads exactly like a model that declined to propose.
for _path in (REPO, _EXPERIMENTS, _SCRIPTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import diagnose_code_memory_stock as stock
import replay_vibe_digest as replay
from tokeneconomizer import api_pricing, pricing
from tokeneconomizer.code_memory.distiller import proof_entries
from tokeneconomizer.code_memory.proof import (resolve_in_root, resolve_symbol, verify_proof,
                                               well_formed)
from tokeneconomizer.microskills.distiller import parse_payload

MODEL = "deepseek-v4-1-flash-1017"
# A JSON object the proposer would have had to return to commit to nothing.
EMPTY_REPLY = '{"extractors": [], "facts": []}'


# ---- what the run recorded ----------------------------------------------------------------

def refusal_counts(stream_path):
    """`{task: {reason: count}}` from the campaign stream's PER-TASK ledger deltas.

    `code_memory.ledger` carries the same refusals twice: `per_task` is what this cell refused and
    `cumulative` is the running total including every cell before it. Reading the cumulative one
    reports a cell that refused one candidate as having refused thirteen, which is exactly the
    kind of number a diagnosis is supposed to explain rather than invent.
    """
    out = {}
    with open(stream_path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            entry = json.loads(line)
            ledger = (entry.get("code_memory") or {}).get("ledger") or {}
            refusals = (ledger.get("per_task") or {}).get("refusals") or {}
            if refusals:
                out[entry["instance"]] = dict(refusals)
    return out


def refusal_total(counts):
    """Every refusal of every tick, by any reason."""
    return sum(sum(reasons.values()) for reasons in counts.values())


# ---- what the replay costs ----------------------------------------------------------------

def cost_usd(effective_tokens, model=MODEL):
    """The dollar cost of `effective_tokens`, on the model's input rate.

    `pricing.effective_tokens` returns fresh-input-token EQUIVALENTS: the output premium and the
    cache discount are already inside the number. Pricing those tokens again at the output rate
    charges the replay four times what it costs, which is the difference between "we cannot afford
    to look" and "this is six cents".
    """
    rates = api_pricing.MISTRAL_RATES.get(model)
    if rates is None:
        raise KeyError(f"no published rate for {model!r}")
    return effective_tokens * rates["input"] / 1e6


def recorded_tokens(series):
    """The proposer tokens the run itself charged, tick by tick, from the rows that carry them.

    This is what a replay of the same six prompts costs, measured rather than guessed: the digest
    is deterministic and seeds 1-2 admitted no card, so the catalogue was empty at every tick and
    the replay renders the same prompts the run sent.
    """
    ticks = {}
    for run_dir in replay.task_dirs(series):
        with open(os.path.join(run_dir, "row.json"), encoding="utf-8") as fh:
            row = json.load(fh)
        if not (row.get("code_memory_attempts") or {}).get("attempts"):
            continue
        spent = row.get("optimizer_tokens")
        if spent:
            ticks[row.get("instance")] = spent
    return ticks


# ---- was the refused card true in the final tree --------------------------------------------

def final_tree_verdict(proofs, root):
    """Whether a card's contracts still hold in `root`, and what the final code still carries.

    `holds` is admission's own test (`verify_proof`: are the observed BYTES still there), asked
    against the seed's final tree instead of the tree the observation was read in. On a sixteen-task
    benchmark almost every file is rewritten after every tick, so that test is uniformly No and says
    nothing about whether the CARD was right -- which is why the two weaker signals are reported
    beside it:

      * `present` -- the cited files still exist, so a refusal is not "the file was deleted";
      * `symbols_resolved` -- the declaration a card cited still resolves to the same kind of node
        in the final code, so a `symbol-absent` refusal on a symbol that had simply not been written
        yet reads as a timing failure rather than as a false card.

    A card standing on no proof cannot be called true on any of them: "nothing contradicted it" is
    not evidence, and the refusal it earned was about evidence.

    The verdict keeps ONE policy with the product (#248), not a second one: the stored proof value
    is a list, and a present non-list container is not a list contract -- `distiller.contract_valid`
    fails it closed, and so does this verdict, without raising. Every entry of a list participates
    (`proof_entries` keeps them all, malformed included) and `verify_proof` fails closed on any
    shape it cannot read, so a malformed entry beside valid ones invalidates the WHOLE contract
    instead of being filtered out to the valid-only result.

    Malformed entries are handled BEFORE any path operation: `well_formed` gates the field shape,
    and the weaker `present`/`symbols_resolved` signals resolve paths only through the product's
    `resolve_in_root` containment, so a non-string, absolute, escaping or null-byte path is never
    joined, stated or read, and nothing is ever read outside root. The reported `broken` path is
    JSON-serializable -- a valid non-empty string, else None.
    """
    if proofs is not None and not isinstance(proofs, list):
        # A present non-list container is not a list contract (#248): fail closed, without raising.
        return {"holds": False, "checked": 0, "broken": [], "present": [], "symbols_resolved": []}
    entries = proof_entries({"proof": proofs})
    broken = []
    present, resolved = set(), set()
    for proof in entries:
        if not isinstance(proof, dict):
            broken.append(None)       # a non-dict entry names no path and invalidates the contract
            continue
        raw_path = proof.get("path")
        # The reported path stays JSON-serializable: a valid non-empty string, else None.
        reported = raw_path if isinstance(raw_path, str) and raw_path else None
        if not verify_proof(root, proof):   # fails closed on any shape, before any read
            broken.append(reported)
        if not well_formed(proof):
            continue                # missing/extra/malformed fields: handled before any path operation
        safe = resolve_in_root(root, raw_path)   # the product's shared root-containment policy
        if safe is None:
            continue                # unsafe path (absolute/../ /null-byte/symlink): never read outside root
        safe_root, target = safe
        try:
            if not target.is_file():
                continue
            present.add(raw_path)
            symbol = proof.get("symbol")
            if symbol:
                _proof, reason = resolve_symbol(safe_root, raw_path, target.read_bytes(), symbol)
                if reason is None:
                    resolved.add(raw_path)
        except (OSError, RuntimeError, ValueError, TypeError, KeyError):
            continue                # any read/resolve failure fails closed; the verdict never raises
    return {"holds": bool(entries) and not broken, "checked": len(entries),
            "broken": broken, "present": sorted(present), "symbols_resolved": sorted(resolved)}


# ---- the proposer the run never journalled ----------------------------------------------

class DryRunProposer:
    """The paid call, minus the bill: keeps the prompt, commits to nothing."""

    def __init__(self, replies):
        self.replies = replies
        self.task = None
        self.prompts = []

    def __call__(self, prompt, model):
        self.prompts.append(prompt)
        self.replies[self.task] = EMPTY_REPLY
        return EMPTY_REPLY, None


class LiveProposer(DryRunProposer):
    """One paid proposer call per tick, on the lane's own model, keyed by the task being folded.

    The transport is the harness's own (`te_harness.vibe`), with the two settings the runner uses
    for a between-task call and for the same reasons: `max_turns=1` and `no_tools=True`, so the
    proposer can neither wander nor read a testbed that task content must not leak into.
    """

    def __init__(self, replies, model=MODEL, thinking="high", timeout=300):
        super().__init__(replies)
        self.model = model
        self.thinking = thinking
        self.timeout = timeout
        self.spent = {}

    def __call__(self, prompt, model):
        from te_harness import vibe
        from tokeneconomizer.trace.vibe import messages
        self.prompts.append(prompt)
        binary, _label = vibe.require_install()
        key = vibe.resolve_api_key(binary)
        print(f"  proposer call for {self.task}: {len(prompt)} chars", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(prefix="te-refusals-") as root:
            home = os.path.join(root, "vibe")
            vibe.write_config(home, self.model)
            usage, _export = vibe.invoke(
                prompt, binary=binary, home=home, model=self.model, workspace=root,
                output_dir=os.path.join(root, "export"), timeout=self.timeout,
                max_turns=1, thinking=self.thinking, no_tools=True,
                env=dict(vibe.run_env(home), MISTRAL_API_KEY=key))
            native = os.path.join(root, "export", "session")
            text = "\n".join(
                block.get("text", "") for entry in messages(native)
                if entry.get("message", {}).get("role") == "assistant"
                for block in entry["message"].get("content", []) if block.get("type") == "text")
        # A CLI that reports no completed turn has spent something unknown, never nothing: `None`
        # is the mechanisms' "unknown", and the fold then charges its approximation rather than 0.
        spent = (pricing.effective_tokens(dict(usage, model=self.model, agent="vibe"))
                 if usage and usage.get("num_turns") else None)
        self.spent[self.task] = spent
        print(f"  -> {len(text)} chars back, {spent!r} effective", file=sys.stderr, flush=True)
        self.replies[self.task] = text
        return text, spent


class _TickDigests:
    """The digest each tick's proposer read, kept from the fold itself.

    `replay()` builds the pre-tick state and drops it, and re-deriving one afterwards is not
    possible: the window slides, so by the last task the digest that fed tick 4 is gone. This
    captures it at the only moment it exists -- immediately before the fold that proposes -- and
    is the same install-on-the-module seam #111 uses for the proposer.
    """

    def __init__(self, stage_cls):
        self.stage_cls = stage_cls
        self.original = None
        self.by_task = {}

    def __enter__(self):
        self.original = self.stage_cls.update
        original, by_task = self.original, self.by_task

        def update(stage, *args, **kwargs):
            by_task[kwargs.get("iid")] = copy.deepcopy(stage.digest)
            return original(stage, *args, **kwargs)

        self.stage_cls.update = update
        return self

    def __exit__(self, *_exc):
        self.stage_cls.update = self.original
        return False


def replay_series(series, proposer_cls, model=MODEL, replies=None):
    """Fold the series through the stage, answering each tick with `proposer_cls`.

    `replies` seeds the journal when the run kept one: the proposer is then only a reader -- the
    #95 path -- and no model is called. It is how the table's own code is checked against a series
    whose answers still exist, before being pointed at one whose answers do not.
    """
    replies = dict(replies or {})
    digests, built = {}, []
    previous = replay.RecordedProposer

    class _Recorded(proposer_cls):
        """The chosen proposer, kept so the caller can read what it SPENT.

        `replay()` builds its proposer and never returns it, so `spent` would otherwise be read
        off the class and every run would report zero whatever it cost.
        """

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            built.append(self)

    replay.RecordedProposer = _Recorded
    try:
        with _TickDigests(replay.CodeMemory) as ticks:
            stage, units, cycles, key = replay.replay(series, replies)
            digests = ticks.by_task
    finally:
        replay.RecordedProposer = previous
    return {"stage": stage, "units": units, "cycles": cycles, "key": key,
            "replies": replies, "digests": digests, "proposer": built[0] if built else None}


# ---- the report --------------------------------------------------------------------------

def refused_rows(report, final_root):
    """One row per candidate a tick REFUSED, with its final-tree verdict.

    Admitted candidates are left out: the question is what admission threw away, and a card it
    kept was already judged against the tree of its own tick -- asking whether the final tree
    still holds it dates the card rather than judging the refusal.
    """
    rows = []
    for cycle in report["cycles"]:
        task = cycle["task"]
        if not cycle["tick"]:
            continue
        digest = report["digests"].get(task)
        _extractors, specs = parse_payload(report["replies"].get(task) or EMPTY_REPLY)
        by_id = {spec.get("id"): spec for spec in specs}
        for verdict in cycle["verdicts"]:
            if verdict["admitted"]:
                continue
            spec = by_id.get(verdict["id"]) or {}
            proofs = []
            for entry in spec.get("sources") or ():
                evidence, _session, _origin, _reason = digest.evidence(entry, final_root)
                if evidence is not None:
                    proofs.append(evidence)
            rows.append({
                "tick": task,
                "id": verdict["id"],
                "reason": verdict["reason"],
                # The whole claim, never a prefix: judging the quality of a card from its first
                # line is how a truncated mechanism reads as a vague one.
                "claim": " ".join((spec.get("claim") or "").split()),
                "injection": " ".join((spec.get("injection") or "").split()),
                "sources": [entry.get("ref") for entry in spec.get("sources") or ()],
                "paths": sorted({proof.get("path") for proof in proofs if proof.get("path")}),
                "proofs": [{"path": proof.get("path"), "symbol": proof.get("symbol"),
                            # No `kind` discriminant (#247): the label is derived from the
                            # six-field contract's shape, as the #188 replay does.
                            "kind": "symbol" if proof.get("symbol") else "file",
                            "sha256": proof.get("sha256")} for proof in proofs],
                "final_tree": final_tree_verdict(proofs, final_root),
            })
    return rows


def journal(path, cell=None):
    """The replies a run logged, by task. `cell` keeps one lane's answers when a log is shared:
    the log is one file per results root, and `instance_id` names only the task."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            call = json.loads(line)
            if cell is not None and call.get("cell") != cell:
                continue
            out[call["instance_id"]] = call.get("response") or ""
    return out


def cell_of(series):
    """`<arm>/<repo>_s<seed>` -- the key the optimizer log files a call under."""
    series = os.path.normpath(series)
    return os.path.basename(os.path.dirname(series)) + "/" + os.path.basename(series)


def report_for(series, live=False, model=MODEL, calls=None):
    """The whole diagnosis for one series: the ticks, the refusals, the estimate, the table."""
    if calls:
        proposer, replies = replay.RecordedProposer, journal(calls, cell_of(series))
    else:
        proposer, replies = (LiveProposer if live else DryRunProposer), None
    mode = "recorded" if calls else ("live" if live else "dry")
    report = replay_series(series, proposer, model=model, replies=replies)
    ticked = [cycle["task"] for cycle in report["cycles"] if cycle["tick"]]
    # The fold fails open on a proposer that raises, and it still stamps `last_propose`, so a
    # broken transport reconciles perfectly and reports zero ticks at zero cost with exit 0. A
    # call that returns no candidate is a different thing: it still ticks. No tick at all in live
    # mode means the proposer raised, and that must never be published as a finding.
    if mode == "live" and not ticked:
        raise RuntimeError(
            f"{series}: the live proposer answered no tick. The fold called it and got nothing "
            "back, which is a broken transport, not a finding about the stock.")
    roots = stock.task_roots(series)
    final_roots = stock.final_roots(roots)
    last_task = sorted(final_roots, key=stock._task_number)[-1]
    final_root = final_roots[last_task]
    stream = os.path.join(series, "_streams",
                          os.path.basename(series).rsplit("_", 1)[0] + "__standalone__stream.jsonl")
    expected = refusal_counts(stream) if os.path.isfile(stream) else {}
    ticks = [cycle["task"] for cycle in report["cycles"] if cycle["tick"]]
    out = {
        "series": series,
        "final_root": final_root,
        "reconciliation": replay.reconcile(report["stage"], os.path.join(
            series, "code_memory_state", os.path.basename(report["key"]) + ".json")),
        "ticks": [{"task": cycle["task"], "prompt_chars": cycle["prompt_chars"]}
                  for cycle in report["cycles"] if cycle["tick"]],
        "expected_refusals": expected,
        "expected_total": refusal_total(expected),
        "recorded_tokens": recorded_tokens(series),
        "mode": mode,
    }
    out["recorded_token_total"] = sum(out["recorded_tokens"].values())
    out["estimated_usd"] = cost_usd(out["recorded_token_total"], model)
    proposer_spent = dict(getattr(report["proposer"], "spent", {}) or {})
    # `spent` holds EFFECTIVE TOKENS, which are input-equivalents, not dollars: summing them and
    # calling the total USD reports a five-cent replay as 191 988 USD.
    out["spent_usd"] = (sum(cost_usd(value, model) for value in proposer_spent.values() if value)
                        if mode == "live" else 0.0)
    out["unpriced_ticks"] = sorted(task for task, value in proposer_spent.items()
                                   if not value) if mode == "live" else []
    out["live_tokens"] = proposer_spent
    out["rows"] = refused_rows(report, final_root) if mode != "dry" else []
    # The answers themselves, never just the verdicts drawn from them. A replay is paid for once;
    # everything a reader might later want to judge the cards by has to survive that one run.
    out["replies"] = dict(report["replies"]) if mode != "dry" else {}
    out["tick_matches_expected"] = {task: (sum((expected.get(task) or {}).values())
                                           == sum(1 for row in out["rows"] if row["tick"] == task))
                                    for task in ticks} if mode != "dry" else None
    return out


def _reconciles(reconciliation):
    """Whether the replay reproduced the state the run saved: the fold's own proof of fidelity.

    The proposer is answered by a stand-in here, so the FACTS cannot be reconciled in a dry run --
    but the clock, the tick cadence and the window the digest retained are decided by the fold
    alone. If those drift, every number below them is about a different run.
    """
    for field in ("now", "last_propose", "facts", "digest_sessions"):
        pair = reconciliation.get(field) or {}
        if pair.get("replay") != pair.get("recorded"):
            return False
    return True


def _print(result):
    print(f"series        {result['series']}")
    print(f"final tree    {result['final_root']}")
    print(f"mode          {result['mode']}")
    print(f"ticks         {len(result['ticks'])}: "
          + ", ".join(f"{t['task']} ({t['prompt_chars']} chars)" for t in result["ticks"]))
    print(f"refusals      {result['expected_total']} recorded: "
          + json.dumps(result["expected_refusals"]))
    print(f"tokens        {len(result['recorded_tokens'])} recorded proposer calls = "
          f"{result['recorded_token_total']:.2f} effective (input-equivalents)")
    print(f"cost          {result['estimated_usd']:.4f} USD at the published input rate")
    print("fold          " + ("reconciles with the saved state"
                              if _reconciles(result["reconciliation"]) else "DIFFERS -- do not trust it"))
    for field, pair in result["reconciliation"].items():
        if isinstance(pair, dict) and "replay" in pair and pair["replay"] != pair["recorded"]:
            print(f"  {field}: replay {pair['replay']!r} recorded {pair['recorded']!r}")
    if result["mode"] != "dry":
        if result["mode"] == "live":
            print(f"spent         {result['spent_usd']:.4f} USD")
            if result.get("unpriced_ticks"):
                print(f"  unpriced (usage incomplete): {result['unpriced_ticks']}")
        matched = all(result["tick_matches_expected"].values())
        print(f"counts        {'match' if matched else 'DIFFER from'} the recorded refusals: "
              f"{json.dumps(result['tick_matches_expected'])}")
        print()
        print("| tick | reason | paths | bytes hold | files present | symbols resolve | card |")
        print("|------|--------|-------|-----------|---------------|-----------------|------|")
        for row in result["rows"]:
            verdict = row["final_tree"]
            print(f"| {row['tick']} | {row['reason']} | {', '.join(row['paths']) or '--'} | "
                  f"{'yes' if verdict['holds'] else 'no'} | "
                  f"{'all' if len(verdict['present']) == verdict['checked'] and verdict['checked'] else 'no'} | "
                  f"{len(verdict['symbols_resolved'])} | {row['claim'][:70]} |")
        total = len(result["rows"])
        held = sum(1 for row in result["rows"] if row["final_tree"]["holds"])
        cited = sum(1 for row in result["rows"] if row["final_tree"]["checked"])
        resolved = sum(1 for row in result["rows"] if row["final_tree"]["symbols_resolved"])
        print()
        print(f"{held} of {total} refused cards still hold byte-for-byte in the final tree "
              f"(the strict admission contract).")
        print(f"{cited} of {total} cited at least one file that still exists, and {resolved} still "
              "resolved a cited declaration there.")
        print("The strict column is the admission's own test and will read No for any file the "
              "later tasks rewrote; the last two say whether the CARD described code still there.")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--series", required=True, help="the cell the run wrote, e.g. .../expressjs_s1")
    ap.add_argument("--live", action="store_true",
                    help="actually call the proposer once per tick (PAID); default is a dry run")
    ap.add_argument("--calls",
                    help="a recorded optimizer_calls.jsonl to answer the ticks from instead: the "
                         "no-cost mode that checks this script against a run whose answers exist")
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--out", help="where to write report.json")
    args = ap.parse_args()
    result = report_for(args.series, live=args.live, model=args.model, calls=args.calls)
    _print(result)
    if args.out:
        os.makedirs(args.out, exist_ok=True)
        with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as fh:
            json.dump({k: v for k, v in result.items() if k not in ("rows", "replies")},
                      fh, indent=1)
        if result["rows"]:
            with open(os.path.join(args.out, "rows.json"), "w", encoding="utf-8") as fh:
                json.dump(result["rows"], fh, indent=1)
        if result["replies"]:
            with open(os.path.join(args.out, "replies.json"), "w", encoding="utf-8") as fh:
                json.dump(result["replies"], fh, indent=1, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
