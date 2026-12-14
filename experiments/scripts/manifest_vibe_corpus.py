#!/usr/bin/env python3
"""Write the provenance manifest of a recorded Vibe campaign, offline.

The manifest is a document of REFERENCES: for each run of the campaign, each `row.json` of
its cell -- baseline included -- the attempt directories that produced it and, for each
attempt, the native export and native session it came from, named by a path relative to the
cell and pinned by a sha256 and a byte count. No transcript, no prompt and no model reply is
ever copied: the traces stay in the results tree, which `.gitignore` keeps out of git (AC4),
and the manifest is what makes them auditable without them.

A campaign can leave more than one results tree, and they do not support the same sentences.
Each one is a RUN of its own in the document, with the role the caller gives it:

  * `reference`   -- the run a report's figures are quoted from;
  * `diagnostic`  -- a run attested for what only it can show (a stream that stopped, spend
                     that landed on no row), never mixed with a reference run's figures.

Usage:
    python experiments/scripts/manifest_vibe_corpus.py \\
        --run replay-20261206 RESULTS/replay-20261206/vibe_webbench_... reference \\
        --run vibe-full-20261206 RESULTS/vibe-full-20261206/vibe_webbench_... diagnostic \\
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

`reason: null` is the only value that says "attested, traced, and verifiable". A line also
carries `reason_text` when it is `unreached`: the sentence the run itself wrote about where
its stream stopped, never the writer's paraphrase of it.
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
from te_bench import former                             # noqa: E402
from tokeneconomizer.microskills import distiller as microskills   # noqa: E402

SCHEMA = "vibe-corpus-manifest/2"

UNREACHED = "unreached"
NO_ATTESTATION = "no-attempt-attestation"
ROOT_RELEASED = "root-released"
TRACE_ABSENT = "trace-absent"
REASONS = (UNREACHED, NO_ATTESTATION, ROOT_RELEASED, TRACE_ABSENT)

# What a run is to a reader. A role is the caller's judgement, so it is the one thing the
# writer cannot derive -- and it is a closed vocabulary, because a third label would be a
# third meaning nobody documented.
ROLES = ("reference", "diagnostic")

_NO_STAMP = ("manifest generation is timestamp-free on purpose: the committed manifest must "
             "stay byte-identical to a regeneration of the same tree")


def run(tree, role, id=None):
    """One recorded results cell, as `build` and the CLI take it."""
    if role not in ROLES:
        raise ValueError(f"unknown run role {role!r}: the schema knows {', '.join(ROLES)}")
    tree = os.path.abspath(tree)
    return {"id": id or os.path.basename(os.path.dirname(tree)), "role": role, "tree": tree}


def build(runs):
    """The manifest document for every run of one campaign."""
    specs = list(runs)
    if not specs:
        raise ValueError("build() needs at least one run")
    for spec in specs:
        if spec.get("role") not in ROLES:
            raise ValueError(f"unknown run role {spec.get('role')!r}: the schema knows "
                             f"{', '.join(ROLES)}")
    ids = [spec["id"] for spec in specs]
    if len(set(ids)) != len(ids):
        raise ValueError(f"two runs share one id: {ids}")
    return {
        "schema": SCHEMA,
        "generator": {"script": "experiments/scripts/manifest_vibe_corpus.py",
                      "note": _NO_STAMP},
        # The arbitration travels WITH the artifact: anyone who opens the manifest alone must
        # learn what the corpus is, not only what it cost (refs #136).
        "corpus": {"kind": "historical smoke/diagnostic replay",
                   "representative": False,
                   "note": "one mono-file project, run to attest the lane end to end; "
                           "explicitly not representative of Code Memory's value",
                   "refs": [136]},
        "runs": [_run_doc(spec) for spec in specs],
    }


def _run_doc(spec):
    """One results tree, as the document states it: envelope, proposer, cells, lines."""
    tree = spec["tree"]
    arms = aggregate.discover_arms(tree)
    rows = sorted(aggregate.collect(tree, arms), key=lambda r: r["source_path"])
    raws = _raws(tree, arms)
    _refuse_unnamed(tree, rows, raws)
    envelope_dir = os.path.dirname(tree)
    envelope = _envelope(envelope_dir)
    stops = (((envelope.get("recorded_results") or {}).get("stream_stop_details")) or {})
    proposer = _proposer(envelope_dir, tree)
    return {
        "id": spec["id"], "role": spec["role"], "cell": os.path.basename(tree),
        "envelope": envelope,
        "ledger": proposer,
        "cells": _cells(tree, rows, raws, stops),
        "summary": _summary(rows, proposer),
        "lines": [_line(tree, row, raws[row["source_path"]], stops.get(row["arm"]))
                  for row in rows],
    }


def _raws(tree, arms):
    """Every `row.json` of the cell, keyed by its path relative to the cell.

    The manifest attests each row it lists, so it enumerates the disk itself instead of
    trusting a walker's de-duplication: a row this map has and `rows` does not is refused by
    `_refuse_unnamed` rather than dropped.
    """
    out = {}
    for arm in arms:
        for path in sorted(glob.glob(os.path.join(tree, arm, "**", "row.json"),
                                     recursive=True)):
            with open(path, encoding="utf-8") as fh:
                out[os.path.relpath(path, tree).replace(os.sep, "/")] = json.load(fh)
    return out


def _refuse_unnamed(tree, rows, raws):
    """A row on disk with no line in the document is an attestation that lost a trial."""
    named = {row["source_path"] for row in rows}
    unnamed = sorted(set(raws) - named)
    if unnamed:
        raise SystemExit(
            f"{tree}: {len(unnamed)} row.json on disk are not part of the compared\n"
            f"  trajectory ({', '.join(unnamed[:3])}), i.e. a re-run of a task the index\n"
            f"  de-duplicates. AC1 attests every row.json, so this writer refuses the tree\n"
            f"  instead of publishing a manifest that silently omits a trial.")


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
    return {"present": True, "ticks": len(calls), "cost_usd": cost,
            "by_task": by_task, "candidates_by_task": candidates,
            "reply_summary": _reply_summary(calls, candidates),
            "calls": _reference(tree, envelope_dir, path), "replies": calls}


def _reply_summary(calls, candidates):
    """How many paid replies there were, and how many SHAPES they share.

    Four ticks that all answered `{"extractors": [], "facts": []}` are one shape paid four
    times, and a gate statement has to say that rather than count four distinct answers.
    """
    chars = [call["response_chars"] for call in calls
             if isinstance(call.get("response_chars"), int)]
    return {"ticks": len(calls),
            "distinct_digests": len({call["reply_sha256"] for call in calls}),
            "min_chars": min(chars) if chars else None,
            "max_chars": max(chars) if chars else None,
            "candidates_total": sum(candidates.values())}


def _cells(tree, rows, raws, stops):
    """One entry per (arm, project, seed): what the cell ran and what the gate did."""
    grouped = {}
    for row in rows:
        grouped.setdefault((row["arm"], row["repo"], str(row["seed"])), []).append(row)
    return [_cell(tree, key, grouped[key], raws, stops) for key in sorted(grouped)]


def _cell(tree, key, rows, raws, stops):
    arm, repo, seed = key
    cell_dir = os.path.join(tree, arm, f"{repo}_s{seed}")
    raw = [raws[row["source_path"]] for row in rows]
    streams = sorted(glob.glob(os.path.join(cell_dir, "_streams", "*.jsonl")))
    lines = []
    for path in streams:
        with open(path, encoding="utf-8") as fh:
            lines += [json.loads(line) for line in fh if line.strip()]
    states = sorted(glob.glob(os.path.join(
        former.read_dir(cell_dir, "code_memory_state"), "*.json")))
    ledger = _ledger(lines)
    series = next((former.field(r, "code_memory_attempts")["series"] for r in raw
                   if (former.field(r, "code_memory_attempts") or {}).get("series")), None)
    config = next((former.field(r, "code_memory_config") for r in raw
                   if former.field(r, "code_memory_config")), None)
    delivered = sum(former.field(r, "code_memory_injected_chars") or 0 for r in raw)
    installed = sum(1 for r in raw
                    if former.field(r, "code_memory_channel_installed") is True)
    return {
        "arm": arm, "repo": repo, "seed": int(seed) if str(seed).isdigit() else seed,
        "cell": f"{arm}/{repo}_s{seed}",
        "rows": len(rows),
        "series": series, "code_memory_config": config,
        # Why this arm's stream stopped, in the run's own words, or None when it ran out.
        "stream_stop": stops.get(arm),
        "state": _state(tree, cell_dir, states[0]) if states else None,
        "stream": _stream(tree, cell_dir, streams[0], len(lines)) if streams else None,
        "ledger": ledger,
        "delivery": {"after_tool_calls": _final(lines, "after_tool_calls"),
                     "injected_chars": delivered,
                     "cards_injected": sum(former.block(l).get("cards_injected")
                                           or 0 for l in lines),
                     "channel_installed": installed},
        "proposer_tokens": {
            "rows": sum((r.get("optimizer_tokens") or 0) for r in raw),
            "stream_final": _final(lines, "proposer_tokens"),
            "ledger_per_task_total": ledger["per_task_totals"].get("proposer_tokens")},
    }


def _summary(rows, proposer):
    """Both cost bases and the proposer's own ledger, per cell, from the same rows.

    The index's two dollar bases answer two questions: what a VALID SERIES can be compared
    on, and what the cell really cost. `api_overhead` is what the rows themselves carry as
    proposer spend; `paid_usd` is what the ledger says was paid. They differ wherever a tick
    landed on a task that never ran -- and that difference is not a rounding, it is spend no
    valid series may absorb.

    Both bases are computed from the COMPARED rows, because `_run_doc` refuses a tree whose
    re-run trials the walker de-duplicates: on the trees this writer accepts,
    `n_trials_total_known == n_tasks`, and the two bases are told apart by `n_valid` and by
    the proposer's paid-versus-billed gap rather than by a hidden extra trial.
    """
    series = aggregate.summarize(rows)
    known = aggregate.total_known(rows)
    lines = {(r["arm"], r["instance"]) for r in rows}
    unreached = {(r["arm"], r["instance"]) for r in rows if r.get("unreached") is True}
    paid, ticks, on_unreached = {}, {}, {}
    for reply in proposer.get("replies") or []:
        arm = reply.get("arm")
        cost = reply.get("cost_usd") or 0.0
        paid[arm] = paid.get(arm, 0.0) + cost
        ticks[arm] = ticks.get(arm, 0) + 1
        if (arm, reply.get("instance")) in unreached \
                or (arm, reply.get("instance")) not in lines:
            on_unreached[arm] = on_unreached.get(arm, 0) + 1
    out = []
    for key in sorted(series):
        a, k = series[key], known[key]
        arm = key[0]
        billed = k["api_overhead"]
        out.append({
            "arm": arm, "repo": key[1], "seed": key[2],
            "n_tasks": a["n"], "n_reached": a["n_reached"],
            "n_unreached": a["n_unreached"], "n_valid": a["n_valid"],
            "n_trials_total_known": k["n"],
            "n_total_known_incomplete": k["incomplete"],
            "valid_series_usd": {"agent": _usd(a["api_valid_cost"]),
                                 "proposer": _usd(a["api_valid_overhead"]),
                                 "total": _usd(a["api_valid_cost"] + a["api_valid_overhead"])},
            "total_known_usd": {"agent": _usd(k["api"]), "proposer": _usd(billed),
                                "total": _usd(k["api"] + billed)},
            "proposer": {"ticks": ticks.get(arm, 0),
                         "ticks_on_unreached": on_unreached.get(arm, 0),
                         "paid_usd": _usd(paid.get(arm, 0.0)),
                         "unattributed_usd": _usd(_usd(paid.get(arm, 0.0)) - _usd(billed))},
        })
    return out


def _usd(value):
    """A dollar as the index publishes it: nine decimals, and never a negative zero.

    Every figure here is a sum of per-row estimates, so ten of them disagree in the last
    bit with the same ten summed in another order. Rounding at the published precision keeps
    the document readable and stops a -1e-19 remainder from reading as a disagreement.
    """
    return round(value, 9) + 0.0


def _final(lines, field):
    """The LAST value of a cumulative stream counter: never a sum.

    The harness writes a running total on every line of a series, so adding the column up
    would charge the first task's spend once per later task. An empty stream has none.
    """
    values = [former.block(line).get(field) for line in lines]
    values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
    return values[-1] if values else None


def _stream(tree, cell_dir, path, count):
    """The cell's append-only stream file, pinned."""
    reference = _reference(tree, cell_dir, path)
    reference["lines"] = count
    return reference


def _state(tree, cell_dir, path):
    """The saved Code Memory state, pinned, with the counters it alone records."""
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
    stream's `code_memory.proposer_tokens` is the same spend in a third shape. The three are
    kept apart so a reader can tell a real disagreement from a reporting one.
    """
    per_task = {}
    cumulative = {}
    for line in lines:
        ledger = former.block(line).get("ledger") or {}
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


def sha256_and_size(path):
    """The sha256 and byte count of one file, in one pass over it.

    Public because the reader that verifies a pin needs the digest of the same bytes this
    writer hashed: two implementations of "the sha256 of a file" is two answers waiting to
    disagree (`native_export_check` imports this one).
    """
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


class ManifestIntegrityError(ValueError):
    """A present artifact differs from the bytes the manifest attests."""


def verified_file_path(root, reference):
    """Resolve a file reference, rejecting changed bytes but allowing an absent corpus.

    The returned path may be absent: consumers already report those gaps separately.
    A file that IS present must match both pins before a consumer reads its contents.
    """
    if not reference:
        return None
    path = os.path.abspath(os.path.join(root, reference["path"]))
    if os.path.exists(path):
        if not os.path.isfile(path) or sha256_and_size(path) != (
                reference.get("sha256"), reference.get("bytes")):
            raise ManifestIntegrityError(f"manifest integrity mismatch: {path}")
    return path


def _reference(base, near, path):
    """A file the manifest points at, pinned: `path` from the cell, `rel` from `near`.

    `near` is the directory a consumer already holds when it follows the reference: the
    attempt directory for a per-attempt artifact, the cell for a per-cell one. So a line's
    transcript is `transcript-attempt1.jsonl` and a cell's state file is
    `code_memory_state/<series>.json`, and neither consumer has to know where the cell sits.
    """
    if not path or not os.path.exists(path):
        return None
    sha, size = sha256_and_size(path) if os.path.isfile(path) else (None, None)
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
    return {"path": _rel(base, session), "rel": _rel(attempt_dir, session),
            **native_trace_fingerprint(session),
            "digest": "sha256(journal name\\0bytes, sorted)"}


def native_trace_fingerprint(session):
    """Pin the sorted journal names and bytes identically for writer and verifier."""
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
    return {"sha256": digest.hexdigest(), "bytes": size, "journal_files": len(journals)}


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
    sha, size = sha256_and_size(path)
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {"path": _rel(base, path), "rel": _rel(attempt_dir, path),
            "sha256": sha, "bytes": size,
            "session_id": data.get("session_id"),
            "outcome": data.get("outcome"), "steps": data.get("steps"),
            "usage": {k: usage.get(k) for k in ("input_tokens", "cached_input_tokens",
                                                "output_tokens", "total_tokens")},
            "cost_usd": data.get("cost_usd")}


def _root(tree, attempt_dir, recorded):
    """The Benchmark Workspace an attempt attests, named from the attempt directory.

    `rel` obeys the same rule as every other per-attempt reference -- the directory the
    reader already holds is the attempt's -- so a consumer with `source_path` and nothing
    else can resolve it. `outside_tree` says the workspace is not even inside the recorded
    cell, which no path relative to the cell can name.
    """
    if not recorded:
        return None
    return {"rel": _rel(attempt_dir, recorded), "present": os.path.isdir(recorded),
            "outside_tree": _inside(tree, recorded) is None}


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
    attested = ((former.field(raw, "code_memory_attempts") or {}).get("attempts") or [])
    observed = former.field(raw, "code_memory_observed_transcript")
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


def _line(tree, row, raw, stop):
    """One `row.json`, as the manifest states it: verdicts, cost, and every attempt."""
    attempt_dir = os.path.join(tree, os.path.dirname(row["source_path"]))
    attempts = _attempts(tree, raw, row, attempt_dir)
    reasons = [a["reason"] for a in attempts if a["reason"]]
    unreached = aggregate.unreached(raw)
    return {
        "arm": row["arm"], "repo": row["repo"], "seed": row["seed"],
        "instance": row["instance"],
        "source_path": row["source_path"],
        "verdicts": {"resolved": raw.get("resolved"),
                     "resolved_p1": raw.get("resolved_p1"),
                     "resolved_p2": raw.get("resolved_p2"),
                     "webbench_attempts": raw.get("webbench_attempts"),
                     "webbench_attempt_results": raw.get("webbench_attempt_results"),
                     "unreached": unreached,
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
        # Only an unreached line has one: the run's own sentence about where it stopped.
        "reason_text": stop if unreached and not attempts else None,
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
    ap.add_argument("--run", nargs=3, action="append", required=True,
                    metavar=("ID", "TREE", "ROLE"),
                    help="one results cell: the id a reader will cite it by, the cell "
                         "directory holding <arm>/<repo>_s<seed>/, and its role "
                         f"({' or '.join(ROLES)}); repeat for each run of the campaign")
    ap.add_argument("--out", required=True, help="where the manifest is written")
    args = ap.parse_args()
    manifest = build([run(tree, role, id=name) for name, tree, role in args.run])
    size = write(manifest, args.out)
    for doc in manifest["runs"]:
        print(f"{doc['id']} ({doc['role']}): {len(doc['lines'])} lines -> {args.out} "
              f"({size} bytes)")


if __name__ == "__main__":
    main()
