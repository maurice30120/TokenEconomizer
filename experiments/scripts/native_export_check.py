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

Usage:
    python experiments/scripts/native_export_check.py \\
        --manifest docs/benchmark/vibe-20261206/manifest.json \\
        --root experiments/results/replay-20261206/vibe_webbench_deepseekv41flash1017 \\
        --out /tmp/native-export.json

Paths in the manifest are relative to the cell root, so `--root` defaults to the
manifest's own directory: a manifest committed with its corpus absent reports every line as
unavailable instead of failing. Nothing here writes to the corpus, calls a model or opens a
socket.
"""
import argparse
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_EXPERIMENTS = os.path.dirname(_HERE)
_REPO = os.path.dirname(_EXPERIMENTS)
sys.path[:0] = [_EXPERIMENTS, _REPO, _HERE]

from te_harness.vibe import export_usage                                   # noqa: E402
from tokeneconomizer import api_pricing                                    # noqa: E402
from tokeneconomizer.trace.vibe import usage as journal_usage              # noqa: E402

USAGE_FIELDS = ("input_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens", "output_tokens")
# An estimate is arithmetic over integers divided by 1e6, so two additions of the same
# terms cannot differ by more than the last bit; anything visible in a cent is a real
# disagreement, not a rounding.
USD_TOLERANCE = 1e-9


def _sha256(path):
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _zero():
    return {"input_tokens": 0, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0, "output_tokens": 0}


def reconcile(manifest, root):
    """The three-way reconciliation of every line of `manifest`, read under `root`."""
    root = os.path.abspath(root)
    model = (manifest.get("envelope") or {}).get("model")
    lines = [_line(line, root, model) for line in manifest["lines"]]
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
    return {"model": model, "root": "absent" if not os.path.isdir(root) else "present",
            "totals": totals, "lines": lines}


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
        if not os.path.isfile(path) or _sha256(path) != export.get("sha256"):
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

    for trace in traces:
        reading = journal_usage(os.path.join(root, trace["path"]))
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
    }
    return out


_VERDICTS = ("row_usage_matches_exports", "row_usd_matches_exports",
             "row_turns_match_exports", "journal_matches_exports", "export_hashes_match")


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
    """The reconciliation as one screen: what agreed, what did not, and on what."""
    totals = report["totals"]
    print(f"root: {report['root']}; model {report['model']}")
    print(f"lines {totals['lines']} ({totals['unavailable_lines']} unavailable, "
          f"{totals['lines_without_export']} with no export)")
    print(f"exports {totals['exports']}, native journals complete "
          f"{totals['journal_complete']}/{totals['exports']}")
    print(f"rows {totals['row_usd']:.9f} USD, exports {totals['export_usd']:.9f} USD, "
          f"journals {totals['journal_usd']:.9f} USD")
    if totals["disagreements"]:
        print(f"!! {totals['disagreements']} line(s) disagree, and the report says which")
        for line in report["lines"]:
            bad = [key for key, value in line["verdicts"].items() if value is False]
            if bad:
                print(f"   {line['arm']}/{line['instance']}: {' '.join(bad)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--manifest", required=True, help="the corpus manifest to read")
    ap.add_argument("--root", help="the cell root the manifest's paths are relative to "
                                   "(default: the manifest's own directory)")
    ap.add_argument("--out", help="write the reconciliation as JSON to this path")
    args = ap.parse_args()

    with open(args.manifest, encoding="utf-8") as fh:
        manifest = json.load(fh)
    report = reconcile(manifest, args.root or os.path.dirname(
        os.path.abspath(args.manifest)))
    print_report(report)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(report, fh, indent=1, sort_keys=True)
            fh.write("\n")
        print(f"-> {args.out}")
    return 0 if not report["totals"]["disagreements"] else 1


if __name__ == "__main__":
    sys.exit(main())
