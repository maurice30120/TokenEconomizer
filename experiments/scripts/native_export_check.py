#!/usr/bin/env python3
"""Reconcile a recorded Vibe cell's rows against the native exports they were priced from.

The aggregator reconciles a row against the series' stream counter. It never opens
`vibe-export-*/export.json`, which is Vibe's own accounting of the same model attempt, so
until now the third leg #129's AC asks for had no code path at all. This reader supplies
it, and it re-uses the two functions the harness already prices rows with, rather than
defining a second price:

  * `te_harness.vibe.export_usage(data, model)` -- the exact mapping row <- export;
  * `tokeneconomizer.trace.vibe.usage(session)` -- the same counters read back out of the
    native session journal, which needs no Vibe install;
  * `tokeneconomizer.api_pricing.estimate(usage, model)` -- the sourced tariff.

Three records per task, compared field by field:

    row.json  usage/dollars   ==  SUM of export.json  usage/dollars
    export.json usage         ==  native session journal (when the journal is complete)
    the manifest's sha256     ==  the bytes on disk right now

A manifest can attest more than one run of the same campaign, and their cells live in
different directories, so a root is named per run:

    python experiments/scripts/native_export_check.py \\
        --manifest docs/benchmark/vibe-20261206/manifest.json \\
        --root replay-20261206=RESULTS/replay-20261206/vibe_webbench_deepseekv41flash1017 \\
        --root vibe-full-20261206=RESULTS/vibe-full-20261206/vibe_webbench_deepseekv41flash1017 \\
        --out /tmp/native-export.json

A bare `--root PATH` applies to every run (the single-run case), and a run with no root is
read under the manifest's own directory: a manifest committed with its corpus absent reports
every line as unavailable instead of failing. Nothing here writes to the corpus, calls a
model or opens a socket.
"""
import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_HERE)
_REPO = os.path.dirname(_EXPERIMENTS)
sys.path[:0] = [_EXPERIMENTS, _REPO, _HERE]

from manifest_vibe_corpus import native_trace_fingerprint, sha256_and_size  # noqa: E402
from te_harness.vibe import export_usage                                   # noqa: E402
from tokeneconomizer import api_pricing                                    # noqa: E402
from tokeneconomizer.trace.vibe import usage as journal_usage              # noqa: E402

USAGE_FIELDS = ("input_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens", "output_tokens")
# An estimate is arithmetic over integers divided by 1e6, so two additions of the same
# terms cannot differ by more than the last bit; anything visible in a cent is a real
# disagreement, not a rounding.
USD_TOLERANCE = 1e-9


def _zero():
    return {"input_tokens": 0, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0, "output_tokens": 0}


def reconcile(manifest, roots=None, run=None):
    """The three-way reconciliation of every run of `manifest`, read under `roots`.

    `roots` is a path (applied to every run) or a mapping from run id to the cell directory
    its paths are relative to. A run with no root is read under the current directory, where
    every line reports itself unavailable rather than failing the report.
    """
    runs = _runs(manifest, run)
    out = []
    for doc in runs:
        root = _root_for(doc, roots)
        model = (doc.get("envelope") or {}).get("model")
        lines = [_line(line, root, model) for line in doc["lines"]]
        out.append({"id": doc["id"], "role": doc["role"], "model": model,
                    "root": "absent" if not os.path.isdir(root) else "present",
                    "totals": _totals(lines), "lines": lines})
    return {"model": (runs[0].get("envelope") or {}).get("model") if runs else None,
            "runs": out, "totals": _combined([doc["totals"] for doc in out])}


def _runs(manifest, run):
    """The runs to reconcile: all of them, or the one `run` names."""
    docs = manifest.get("runs") or []
    if run is None:
        return docs
    named = [doc for doc in docs if doc["id"] == run]
    if not named:
        raise SystemExit(f"this manifest attests no run {run!r}: it names "
                         f"{', '.join(doc['id'] for doc in docs) or 'none'}")
    return named


def _root_for(doc, roots):
    """Where one run's relative paths resolve: its own entry, a shared path, or nowhere."""
    if isinstance(roots, dict):
        return os.path.abspath(roots.get(doc["id"], "."))
    return os.path.abspath(roots or ".")


def _totals(lines):
    totals = {"lines": len(lines), "exports": 0, "journal_complete": 0,
              "lines_without_export": 0, "unavailable_lines": 0,
              "row_usd": 0.0, "export_usd": 0.0, "journal_usd": 0.0, "disagreements": 0}
    for line in lines:
        totals["exports"] += line["exports"]
        totals["journal_complete"] += line["journal_status"]["complete"]
        if not line["exports"]:
            totals["lines_without_export"] += 1
        if not line["available"]:
            totals["unavailable_lines"] += 1
        totals["row_usd"] += (line["row"] or {}).get("usd") or 0.0
        totals["export_usd"] += line["exports_total"]["usd"]
        totals["journal_usd"] += line["journal_total"]["usd"]
        if any(value is False for value in line["verdicts"].values()):
            totals["disagreements"] += 1
    totals["row_usd"] = round(totals["row_usd"], 9)
    totals["export_usd"] = round(totals["export_usd"], 9)
    totals["journal_usd"] = round(totals["journal_usd"], 9)
    return totals


def _combined(totals):
    """Every run's counters added up, so a single cell still prints one set of figures."""
    out = dict(totals[0]) if totals else {}
    for other in totals[1:]:
        for key, value in other.items():
            out[key] = out.get(key, 0) + value
    for key in ("row_usd", "export_usd", "journal_usd"):
        if key in out:
            out[key] = round(out[key], 9)
    return out


def _line(line, root, model):
    """One task: what its row says, what its exports say, what the native journals say."""
    exports = [attempt["native_export"] for attempt in line["attempts"]
               if attempt.get("native_export")]
    traces = [attempt["native_trace"] for attempt in line["attempts"]
              if attempt.get("native_trace")]
    out = {"arm": line["arm"], "instance": line["instance"],
           "source_path": line["source_path"], "exports": len(exports),
           "available": True,
           "row": None, "exports_total": {"usage": _zero(), "usd": 0.0, "steps": 0},
           "journal_total": {"usage": _zero(), "usd": 0.0, "requests": 0},
           "journal_status": {"complete": 0, "partial": 0, "absent": 0},
           "verdicts": {}}
    row_path = os.path.join(root, line["source_path"])
    if not os.path.isfile(row_path):
        out["available"] = False
        out["verdicts"] = {key: None for key in _VERDICTS}
        return out
    with open(row_path, encoding="utf-8") as fh:
        row = json.load(fh)
    estimate = row.get("api_cost_estimate") or {}
    out["row"] = {"usage": {field: row.get(field) for field in USAGE_FIELDS},
                  "usd": estimate.get("usd"), "num_turns": row.get("num_turns"),
                  "tokens_total": row.get("tokens_total")}

    hashes_match = True
    exported_usage = _zero()
    exported_usd = 0.0
    steps = 0
    complete_usage = _zero()
    complete_usd = 0.0
    requests = 0
    for export in exports:
        path = os.path.join(root, export["path"])
        if not os.path.isfile(path) or sha256_and_size(path)[0] != export.get("sha256"):
            hashes_match = False
        mapped = None
        try:
            with open(path, encoding="utf-8") as fh:
                mapped = export_usage(json.load(fh), model)
        except (OSError, ValueError, RuntimeError):
            mapped = None
        if mapped is None:
            continue
        for field in USAGE_FIELDS:
            exported_usage[field] += mapped[field]
        price = mapped.get("api_cost_estimate") or {}
        exported_usd += price.get("usd") or 0.0
        steps += mapped.get("num_turns") or 0

    trace_hashes_match = True
    for trace in traces:
        path = os.path.join(root, trace["path"])
        if not os.path.isdir(path) or native_trace_fingerprint(path) != {
                key: trace.get(key) for key in ("sha256", "bytes", "journal_files")}:
            trace_hashes_match = False
        reading = journal_usage(path)
        out["journal_status"][reading["usage_status"]] = (
            out["journal_status"].get(reading["usage_status"], 0) + 1)
        if reading["usage_status"] != "complete":
            # A journal cut mid-session is named and never priced: the estimate would be
            # arithmetic on counters that are not the session's whole spend.
            continue
        for field in USAGE_FIELDS:
            complete_usage[field] += reading[field]
        complete_usd += ((reading.get("api_cost_estimate") or {}).get("usd")) or 0.0
        requests += reading.get("requests") or 0

    out["exports_total"] = {"usage": exported_usage, "usd": exported_usd, "steps": steps}
    out["journal_total"] = {"usage": complete_usage, "usd": complete_usd,
                            "requests": requests}
    out["verdicts"] = {
        # A row with no export was never priced from one: the absence is stated, not scored.
        "row_usage_matches_exports": (_matches(out["row"]["usage"], exported_usage)
                                      if exports else None),
        "row_usd_matches_exports": (_close(out["row"]["usd"], exported_usd)
                                    if exports and out["row"]["usd"] is not None else None),
        "row_turns_match_exports": (out["row"]["num_turns"] == steps
                                    if exports else None),
        "journal_matches_exports": _journal_verdict(
            out["journal_status"], complete_usage, complete_usd,
            exported_usage, exported_usd, len(exports)),
        "export_hashes_match": hashes_match if exports else None,
        "native_trace_hashes_match": trace_hashes_match if traces else None,
    }
    return out


_VERDICTS = ("row_usage_matches_exports", "row_usd_matches_exports",
             "row_turns_match_exports", "journal_matches_exports", "export_hashes_match",
             "native_trace_hashes_match")


def _journal_verdict(status, complete_usage, complete_usd, exported_usage, exported_usd,
                     exports):
    """Whether the native journals reproduce the exports -- only when every one is whole.

    A partially complete set is compared on nothing: the exports it would have to match are
    all of them, and pricing a cut journal would be an invented figure (the `partial` status
    is reported instead).
    """
    if not exports or status["complete"] != exports:
        return None
    return (_matches(complete_usage, exported_usage)
            and _close(complete_usd, exported_usd))


def _matches(row_side, export_side):
    """The row's usage fields against the sum of its exports', field by field."""
    return all(row_side.get(field) == export_side.get(field) for field in USAGE_FIELDS)


def _close(left, right):
    if left is None or right is None:
        return None
    return abs(left - right) <= USD_TOLERANCE


def print_report(report):
    """The reconciliation as one screen per run: what agreed, what did not, and on what."""
    for run in report["runs"]:
        totals = run["totals"]
        print(f"run {run['id']} ({run['role']}): root {run['root']}; model {run['model']}")
        print(f"  lines {totals['lines']} ({totals['unavailable_lines']} unavailable, "
              f"{totals['lines_without_export']} with no export)")
        print(f"  exports {totals['exports']}, native journals complete "
              f"{totals['journal_complete']}/{totals['exports']}")
        print(f"  rows {totals['row_usd']:.9f} USD, exports {totals['export_usd']:.9f} USD, "
              f"journals {totals['journal_usd']:.9f} USD")
        if totals["disagreements"]:
            print(f"!! {totals['disagreements']} line(s) disagree, and the report says which")
            for line in run["lines"]:
                bad = [key for key, value in line["verdicts"].items() if value is False]
                if bad:
                    print(f"   {line['arm']}/{line['instance']}: {' '.join(bad)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", required=True, help="the corpus manifest to read")
    ap.add_argument("--root", action="append", metavar="[RUN=]PATH",
                    help="the cell directory a run's paths are relative to; bare PATH "
                         "applies to every run. Default: the manifest's own directory")
    ap.add_argument("--run", help="reconcile only this run of the manifest")
    ap.add_argument("--out", help="write the reconciliation as JSON to this path")
    args = ap.parse_args()

    with open(args.manifest, encoding="utf-8") as fh:
        manifest = json.load(fh)
    root = _roots(args.root, manifest, os.path.dirname(os.path.abspath(args.manifest)))
    report = reconcile(manifest, root, args.run)
    print_report(report)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(report, fh, indent=1, sort_keys=True)
            fh.write("\n")
        print(f"-> {args.out}")
    return 0 if not report["totals"].get("disagreements") else 1


def _roots(values, manifest, default):
    """`--root` as a mapping run id -> cell directory, defaulting to the manifest's own.

    A named root applies to its run; a bare path applies to every run; a run nobody names is
    read under the manifest's own directory, where it reports its lines as unavailable
    instead of resolving them against whatever the shell's cwd happens to be.
    """
    ids = [doc["id"] for doc in manifest.get("runs") or []]
    roots = {run_id: default for run_id in ids}
    for value in values or []:
        name, sep, path = value.partition("=")
        if sep and name in ids:
            roots[name] = path
        else:
            roots = {run_id: value for run_id in ids}
    return roots


if __name__ == "__main__":
    sys.exit(main())
