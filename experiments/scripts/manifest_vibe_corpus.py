#!/usr/bin/env python3
"""Write the provenance manifest of a recorded Vibe results cell, offline.

The manifest is a document of REFERENCES: for each `row.json` of the cell -- baseline
included -- the attempt directories that produced it and, for each attempt, the native
export and native session it came from, named by a path relative to the cell and pinned by
a sha256 and a byte count. No transcript, no prompt and no model reply is ever copied: the
traces stay in the results tree, which `.gitignore` keeps out of git (AC4), and the
manifest is what makes them auditable without them.

Usage:
    python experiments/scripts/manifest_vibe_corpus.py \\
        --tree experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017 \\
        --out docs/benchmark/vibe-20261206/manifest.json

The only writer of the schema, and deliberately timestamp-free: the acceptance check is
that the versioned file is byte-identical to a fresh regeneration, so a field that moves
between two runs of the same tree would make the check meaningless. Nothing here calls a
model, opens a socket or reads a clock.

Every attempt carries one of four reasons when it cannot be attached, and they must never
be conflated:

  * `unreached`               -- the Web-Bench stream stopped earlier; nothing ever ran;
  * `no-attempt-attestation`  -- the arm attests no per-attempt identity (baseline);
  * `root-released`           -- attested, but its Benchmark Workspace is gone, so the
                                 proofs cannot be re-verified against the tree they read;
  * `trace-absent`            -- attested and named, but no native session exists.

`reason: null` is the only value that says "attested, traced, and verifiable".
"""
import argparse
import glob
import hashlib
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [_HERE, os.path.dirname(_HERE),
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]

import aggregate                                        # noqa: E402
from tokeneconomizer.microskills import distiller as microskills   # noqa: E402

SCHEMA = "vibe-corpus-manifest/1"

UNREACHED = "unreached"
NO_ATTESTATION = "no-attempt-attestation"
ROOT_RELEASED = "root-released"
TRACE_ABSENT = "trace-absent"
REASONS = (UNREACHED, NO_ATTESTATION, ROOT_RELEASED, TRACE_ABSENT)

_NO_STAMP = ("manifest generation is timestamp-free on purpose: the committed manifest must "
             "stay byte-identical to a regeneration of the same tree")


def build(tree):
    """The manifest document for one results cell."""
    tree = os.path.abspath(tree)
    arms = aggregate.discover_arms(tree)
    rows = sorted(aggregate._rows_on_disk(tree, arms), key=lambda r: r["source_path"])
    raws = {}
    for row in rows:
        with open(os.path.join(tree, row["source_path"]), encoding="utf-8") as fh:
            raws[row["source_path"]] = json.load(fh)
    return {
        "schema": SCHEMA,
        "generator": {"script": "experiments/scripts/manifest_vibe_corpus.py",
                      "note": _NO_STAMP},
        # The arbitration travels WITH the artifact: anyone who opens the manifest alone must
        # learn what the corpus is, not only what it cost (refs #136).
        "corpus": {"kind": "historical smoke/diagnostic replay",
                   "representative": False,
                   "note": "one mono-file project, run to attest the lane end to end; "
                           "explicitly not representative of Knowledge's value",
                   "refs": [136]},
        "envelope": _envelope(os.path.dirname(tree)),
        "ledger": _proposer(os.path.dirname(tree), tree),
        "cells": _cells(tree, rows, raws),
        "lines": [_line(tree, row, raws[row["source_path"]]) for row in rows],
    }


def _envelope(envelope_dir):
    """What the run recorded about itself, as `run_manifest.json` states it.

    `recorded_results` is kept as the launcher wrote it and is NOT the report's source of
    truth: it is a summary written beside the run, while the reconciled figures come from
    the rows through `aggregate.summarize()`. The distinction is why it has its own name.
    """
    path = os.path.join(envelope_dir, "run_manifest.json")
    if not os.path.isfile(path):
        return {"present": False}
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    kept = {}
    for key in ("model", "provider", "backend", "vibe_version", "source_code", "branch",
                "webbench_revision", "campaign", "full_campaign", "decisions", "approval",
                "status", "completed_at", "pricing"):
        if key in data:
            kept[key] = data[key]
    kept["present"] = True
    if isinstance(data.get("results"), dict):
        kept["recorded_results"] = data["results"]
    return kept


def _proposer(envelope_dir, tree):
    """The paid proposer ticks, as counters and reply hashes: never the reply itself.

    `optimizer_calls.jsonl` logs `prompt_head`/`prompt_tail` and the whole `response`, so it
    is run data and stays out of git. What the manifest keeps is what a gate statement
    needs: how many ticks were paid, what each cost, and how many candidates each returned.
    """
    path = os.path.join(envelope_dir, "logs", "optimizer_calls.jsonl")
    if not os.path.isfile(path):
        return {"present": False, "ticks": 0}
    calls, by_task, candidates = [], {}, {}
    cost = 0.0
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            call = json.loads(line)
            usage = call.get("usage") or {}
            usd = (usage.get("api_cost_estimate") or {}).get("usd") or 0.0
            reply = call.get("response") or ""
            extractors, facts = microskills.parse_payload(reply)
            task = call.get("instance_id") or ""
            cost += usd
            by_task[task] = by_task.get(task, 0.0) + usd
            candidates[task] = candidates.get(task, 0) + len(extractors) + len(facts)
            calls.append({"instance": task, "arm": call.get("arm"),
                          "cost_usd": usd, "response_chars": call.get("response_chars"),
                          "reply_sha256": hashlib.sha256(
                              reply.encode("utf-8")).hexdigest(),
                          "candidates": candidates[task]})
    reference = _reference(tree, envelope_dir, path)
    return {"present": True, "ticks": len(calls), "cost_usd": cost,
            "by_task": by_task, "candidates_by_task": candidates,
            "calls": reference, "replies": calls}


def _cells(tree, rows, raws):
    """One entry per (arm, project, seed): what the cell ran and what the gate did."""
    grouped = {}
    for row in rows:
        grouped.setdefault((row["arm"], row["repo"], str(row["seed"])), []).append(row)
    return [_cell(tree, key, grouped[key], raws) for key in sorted(grouped)]


def _cell(tree, key, rows, raws):
    arm, repo, seed = key
    cell_dir = os.path.join(tree, arm, f"{repo}_s{seed}")
    raw = [raws[row["source_path"]] for row in rows]
    streams = sorted(glob.glob(os.path.join(cell_dir, "_streams", "*.jsonl")))
    lines = []
    for path in streams:
        with open(path, encoding="utf-8") as fh:
            lines += [json.loads(line) for line in fh if line.strip()]
    states = sorted(glob.glob(os.path.join(cell_dir, "knowledge_state", "*.json")))
    ledger = _ledger(lines)
    series = next((r["knowledge_attempts"]["series"] for r in raw
                   if (r.get("knowledge_attempts") or {}).get("series")), None)
    config = next((r["knowledge_config"] for r in raw if r.get("knowledge_config")), None)
    delivered = sum(r.get("knowledge_injected_chars") or 0 for r in raw)
    installed = sum(1 for r in raw if r.get("knowledge_channel_installed") is True)
    return {
        "arm": arm, "repo": repo, "seed": int(seed) if str(seed).isdigit() else seed,
        "cell": f"{arm}/{repo}_s{seed}",
        "rows": len(rows),
        "series": series, "knowledge_config": config,
        "state": _state(tree, cell_dir, states[0]) if states else None,
        "stream": _stream(tree, cell_dir, streams[0], len(lines)) if streams else None,
        "ledger": ledger,
        "delivery": {"after_tool_calls": _final(lines, "after_tool_calls"),
                     "injected_chars": delivered,
                     "cards_injected": sum((l.get("knowledge") or {}).get("cards_injected")
                                           or 0 for l in lines),
                     "channel_installed": installed},
        "proposer_tokens": {
            "rows": sum((r.get("optimizer_tokens") or 0) for r in raw),
            "stream_final": _final(lines, "proposer_tokens"),
            "ledger_per_task_total": ledger["per_task_totals"].get("proposer_tokens")},
    }


def _final(lines, field):
    """The LAST value of a cumulative stream counter: never a sum.

    The harness writes a running total on every line of a series, so adding the column up
    would charge the first task's spend once per later task. An empty stream has none.
    """
    values = [(line.get("knowledge") or {}).get(field) for line in lines]
    values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return values[-1] if values else None


def _stream(tree, cell_dir, path, count):
    """The cell's append-only stream file, pinned."""
    reference = _reference(tree, cell_dir, path)
    reference["lines"] = count
    return reference


def _state(tree, cell_dir, path):
    """The saved Knowledge state, pinned, with the counters it alone records."""
    reference = _reference(tree, cell_dir, path)
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    reference["counters"] = {
        "facts": len(data.get("facts") or {}),
        "extractors": len(data.get("extractors") or {}),
        "forgotten": len(data.get("forgotten") or {}),
        "digest_sessions": len((data.get("digest") or {}).get("sessions") or []),
        "opt_tokens": data.get("opt_tokens"),
        "last_propose": data.get("last_propose"),
        "now": data.get("now"),
    }
    return reference


def _ledger(lines):
    """The mechanism ledger: per-task shares summed, the cumulative as a FINAL value.

    `ledger.per_task` is the task's own share and adds up to `ledger.cumulative`; the
    stream's `knowledge.proposer_tokens` is the same spend in a third shape. The three are
    kept apart so a reader can tell a real disagreement from a reporting one.
    """
    per_task = {}
    cumulative = {}
    for line in lines:
        ledger = (line.get("knowledge") or {}).get("ledger") or {}
        for field, value in (ledger.get("per_task") or {}).items():
            if isinstance(value, dict):
                bucket = per_task.setdefault(field, {})
                for key, count in value.items():
                    bucket[key] = bucket.get(key, 0) + count
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                per_task[field] = per_task.get(field, 0) + value
        if ledger.get("cumulative"):
            cumulative = ledger["cumulative"]
    ordered = {field: per_task[field] for field in sorted(per_task)}
    return {"per_task_totals": ordered, "cumulative_final": cumulative}


def _rel(base, path):
    """`path` relative to `base`, always portable: never an absolute path.

    A relative path may climb (`../logs/optimizer_calls.jsonl` is the envelope's own
    proposer log, one level above the cell). It still names a place inside the recorded
    corpus, and it never carries the machine's home directory into the manifest.
    """
    if not path:
        return None
    return os.path.relpath(os.path.abspath(path), base).replace(os.sep, "/")


def _inside(base, path):
    """`path` relative to `base` only when it is BELOW it, else None.

    Used for an attested root: a workspace outside the cell is recorded as unattestable
    (`outside_tree`) rather than as a path that climbs out of the corpus.
    """
    rel = _rel(base, path)
    return None if rel is None or rel.startswith(os.pardir) else rel


def _sha256(path):
    """The sha256 and byte count of one file."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


def _reference(base, near, path):
    """A file the manifest points at, pinned: `path` from the cell, `rel` from `near`.

    `near` is the directory a consumer already holds when it follows the reference: the
    attempt directory for a per-attempt artifact, the cell for a per-cell one. So a line's
    transcript is `transcript-attempt1.jsonl` and a cell's state file is
    `knowledge_state/<series>.json`, and neither consumer has to know where the cell sits.
    """
    if not path or not os.path.exists(path):
        return None
    sha, size = _sha256(path) if os.path.isfile(path) else (None, None)
    return {"path": _rel(base, path), "rel": _rel(near, path),
            "sha256": sha, "bytes": size}


def _exports(attempt_dir):
    """The native export dirs of one attempt, in the order the attempts were made.

    `vibe-export-<random>` carries no attempt index -- only its mtime orders two exports
    of the same task, which is why an export mapped this way is marked `mtime-order` and
    never `recorded`.
    """
    found = [d for d in glob.glob(os.path.join(attempt_dir, "vibe-export-*"))
             if os.path.isdir(d)]
    return sorted(found, key=lambda d: (os.path.getmtime(d), os.path.basename(d)))


def _native_trace(base, attempt_dir, export_dir):
    """The native session of one export, pinned over its journal -- the raw trace itself
    stays out of git, and this is what lets a reader verify it without being given it."""
    session = os.path.join(export_dir, "session")
    if not os.path.isdir(session):
        return None
    journals = sorted(glob.glob(os.path.join(session, "journal", "*.jsonl")))
    digest = hashlib.sha256()
    size = 0
    for journal in journals:
        with open(journal, "rb") as fh:
            data = fh.read()
        digest.update(os.path.basename(journal).encode("utf-8"))
        digest.update(b"\0")
        digest.update(data)
        size += len(data)
    return {"path": _rel(base, session), "rel": _rel(attempt_dir, session),
            "sha256": digest.hexdigest(), "bytes": size,
            "journal_files": len(journals), "digest": "sha256(journal name\\0bytes, sorted)"}


def _native_export(base, attempt_dir, export_dir):
    """`export.json`, pinned, with the native accounting it is the only record of.

    The file also carries the whole Vibe `config` block (providers, model aliases, prices);
    that is configuration, not provenance, and it stays out of the manifest.
    """
    path = os.path.join(export_dir, "export.json")
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except ValueError:
            return None
    sha, size = _sha256(path)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {"path": _rel(base, path), "rel": _rel(attempt_dir, path),
            "sha256": sha, "bytes": size,
            "session_id": data.get("session_id"),
            "outcome": data.get("outcome"), "steps": data.get("steps"),
            "usage": {k: usage.get(k) for k in ("input_tokens", "cached_input_tokens",
                                                "output_tokens", "total_tokens")},
            "cost_usd": data.get("cost_usd")}


def _root(base, attempt_dir, recorded):
    """The Benchmark Workspace an attempt attests, as a path relative to the cell."""
    if not recorded:
        return None
    rel = _inside(base, recorded)
    return {"rel": rel, "present": os.path.isdir(recorded),
            "outside_tree": rel is None}


def _attempt(base, attempt_dir, instance, index, *, attested, export=None,
             attribution=None, root=None, transcript=None):
    """One Benchmark Attempt, with what it can be attached to and what is missing."""
    trace = _native_trace(base, attempt_dir, export) if export else None
    exported = _native_export(base, attempt_dir, export) if export else None
    present = bool(root and root["present"])
    if attested:
        if trace is None:
            reason = TRACE_ABSENT
        elif root is not None and not present:
            reason = ROOT_RELEASED
        else:
            reason = None
    else:
        reason = NO_ATTESTATION if trace is not None else TRACE_ABSENT
    return {"id": f"{instance}#attempt{index}" if attested else f"{instance}#export{index}",
            "index": index, "attested": attested, "attribution": attribution,
            "attached": trace is not None, "reason": reason,
            "native_trace": trace, "native_export": exported,
            "transcript": transcript, "root": root}


def _attempts(tree, raw, row, attempt_dir):
    """Every attempt of one task, attested ones first and in their recorded order."""
    exports = _exports(attempt_dir)
    attested = ((raw.get("knowledge_attempts") or {}).get("attempts") or [])
    observed = raw.get("knowledge_observed_transcript")
    recorded = os.path.basename(os.path.dirname(observed)) if observed else None
    taken = {}
    if attested and recorded:
        # The row names the session its proofs were verified against: that is the LAST
        # attempt's, and the only export-to-attempt link the corpus records.
        for position in range(len(exports) - 1, -1, -1):
            if os.path.basename(exports[position]) == recorded:
                taken[len(attested) - 1] = exports[position]
                break
    spare = [e for e in exports if e not in taken.values()]
    out, spare_index = [], 0
    for n, attempt in enumerate(attested, start=1):
        export = taken.get(n - 1)
        attribution = "recorded" if export is not None else None
        if export is None and spare_index < len(spare):
            export = spare[spare_index]
            spare_index += 1
            attribution = "mtime-order"
        root = _root(tree, attempt_dir, attempt.get("root"))
        transcript = _reference(tree, attempt_dir,
                                os.path.join(attempt_dir, attempt.get("transcript") or ""))
        out.append(_attempt(tree, attempt_dir, row["instance"], attempt.get("index") or n,
                            attested=True, export=export, attribution=attribution,
                            root=root, transcript=transcript))
    if attested:
        return out
    # No per-attempt attestation: the exports are all the evidence there is, and the row
    # still says how many model attempts were made.
    claimed = int(row.get("webbench_attempts") or 0) if isinstance(
        row.get("webbench_attempts"), int) else 0
    for n in range(max(len(exports), claimed)):
        export = exports[n] if n < len(exports) else None
        out.append(_attempt(tree, attempt_dir, row["instance"], n + 1, attested=False,
                            export=export,
                            attribution="mtime-order" if export else None))
    return out


def _line(tree, row, raw):
    """One `row.json`, as the manifest states it: verdicts, cost, and every attempt."""
    attempt_dir = os.path.join(tree, os.path.dirname(row["source_path"]))
    attempts = _attempts(tree, raw, row, attempt_dir)
    reasons = [a["reason"] for a in attempts if a["reason"]]
    return {
        "arm": row["arm"], "repo": row["repo"], "seed": row["seed"],
        "instance": row["instance"],
        "source_path": row["source_path"], "slot": row["_slot"],
        "verdicts": {"resolved": raw.get("resolved"),
                     "resolved_p1": raw.get("resolved_p1"),
                     "resolved_p2": raw.get("resolved_p2"),
                     "webbench_attempts": raw.get("webbench_attempts"),
                     "webbench_attempt_results": raw.get("webbench_attempt_results"),
                     "unreached": aggregate.unreached(raw),
                     "stream_broken": raw.get("stream_broken"),
                     "is_error": raw.get("is_error"),
                     "not_graded": row["not_graded"],
                     "usage_incomplete": row["usage_incomplete"],
                     "vibe_outcome": raw.get("vibe_outcome")},
        "usage": {"input_tokens": row["input_tokens"],
                  "cache_read_input_tokens": row["cache_read_input_tokens"],
                  "cache_creation_input_tokens": row["cache_creation_input_tokens"],
                  "output_tokens": row["output_tokens"],
                  "tokens_total": row["tokens_total"],
                  "num_turns": row["num_turns"],
                  "usage_status": ("incomplete" if row["usage_incomplete"]
                                   else "complete")},
        "cost": {"agent_usd": row["api_estimated_cost_usd"],
                 "proposer_usd": row["api_estimated_overhead_usd"],
                 "total_usd": row["api_estimated_total_usd"],
                 "basis": row["api_estimate_basis"], "model": row["model"],
                 "price_source": row["api_price_source"],
                 "price_verified_on": row["api_price_verified_on"]},
        "tokens": {"effective": row["effective_tokens"],
                   "overhead": row["overhead_tokens"],
                   "cost_effective": row["cost_effective_tokens"]},
        "transcript": _reference(tree, attempt_dir,
                                 os.path.join(attempt_dir, "transcript.jsonl")),
        "attempts": attempts,
        "attachment": {"attempts": len(attempts),
                       "traced": sum(1 for a in attempts if a["attached"]),
                       "fully_attached": sum(1 for a in attempts if a["reason"] is None),
                       "reasons": {r: reasons.count(r) for r in REASONS if r in reasons}},
        "reason": _line_reason(attempts, raw),
        "native_trace": attempts[-1]["native_trace"] if attempts else None,
        "native_export": attempts[-1]["native_export"] if attempts else None,
    }


def _line_reason(attempts, raw):
    """The line's own reason: null only when every attempt is attached and verifiable."""
    if not attempts:
        return UNREACHED if aggregate.unreached(raw) else TRACE_ABSENT
    reasons = [a["reason"] for a in attempts if a["reason"]]
    if not reasons:
        return None
    for reason in (NO_ATTESTATION, TRACE_ABSENT, ROOT_RELEASED):
        if reason in reasons:
            return reason
    return None


def render(manifest):
    """The document as it is written: stable key order, so two runs agree byte for byte."""
    return json.dumps(manifest, indent=2, sort_keys=True) + "\n"


def write(manifest, path):
    """Write one manifest, creating its directory; return the bytes written."""
    text = render(manifest)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    return len(text.encode("utf-8"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--tree", required=True,
                    help="one results cell, the directory holding <arm>/<repo>_s<seed>/")
    ap.add_argument("--out", required=True, help="where the manifest is written")
    args = ap.parse_args()
    manifest = build(args.tree)
    size = write(manifest, args.out)
    print(f"{len(manifest['lines'])} lines -> {args.out} ({size} bytes)")


if __name__ == "__main__":
    main()
