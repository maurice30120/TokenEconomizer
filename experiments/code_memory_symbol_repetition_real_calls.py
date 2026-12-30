"""Drive real Vibe headless calls for the CM symbol-repetition validation, with provenance.

This is the ONLY module in this validation chain that contacts a model, and it does so only when
explicitly run: it reads the exported prompts, sends each one to `vibe -p` (headless, one turn,
price- and time-capped), and records the raw response together with its provenance (Vibe version,
effective model, token usage, cost, stop reason, prompt and response hashes, UTC timestamps).

It never invents a response: a call that fails, times out or hits its price cap is recorded as
failed and left unanswered, so the validation build refuses it instead of measuring a fabrication.

Usage:
    .venv/bin/python experiments/code_memory_symbol_repetition_real_calls.py \
        --prompts experiments/symbol-repetition-model-validation/prompts-to-send.json \
        --only pure_reread:9 --only new_comment:9 --only qualified_collision:9 \
        --out experiments/symbol-repetition-model-validation
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
REPOSITORY = EXPERIMENTS.parent
for _path in (str(REPOSITORY), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

SCRATCH = Path("/tmp/te-cm-real-model-calls")


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _vibe_version():
    try:
        out = subprocess.run(["vibe", "--version"], capture_output=True, text=True, timeout=60)
        return (out.stdout or out.stderr).strip()
    except Exception as exc:                                    # pragma: no cover - environment
        return f"unavailable: {type(exc).__name__}"


def run_call(prompt_path, workdir, export_dir, *, max_price, max_turns, time_limit, model):
    """One real headless call. Returns the raw response text and its provenance record."""
    export_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "vibe", "-p", "--prompt-file", str(prompt_path),
        "--output", "text",
        "--output-dir", str(export_dir),
        "--workdir", str(workdir),
        "--trust",
        "--max-turns", str(max_turns),
        "--max-price", str(max_price),
        "--time-limit", str(time_limit),
    ]
    if model:
        command += ["--model", model]
    started = _now()
    try:
        completed = subprocess.run(command, capture_output=True, text=True,
                                   timeout=time_limit + 120, cwd=str(workdir))
        raw = completed.stdout
        returncode = completed.returncode
        stderr = completed.stderr[-2000:]
    except subprocess.TimeoutExpired as exc:
        raw, returncode, stderr = "", -1, f"TimeoutExpired: {exc}"
    record = {
        "command": command,
        "started_utc": started,
        "finished_utc": _now(),
        "returncode": returncode,
        "stderr_tail": stderr,
        "prompt_sha256": _sha(prompt_path.read_text(encoding="utf-8")),
        "prompt_chars": len(prompt_path.read_text(encoding="utf-8")),
        "response_sha256": _sha(raw) if raw else None,
        "response_chars": len(raw),
    }
    export = export_dir / "export.json"
    if export.exists():
        try:
            data = json.loads(export.read_text(encoding="utf-8"))
            record["export"] = {key: data.get(key) for key in
                                ("vibe_version", "model", "effective_model", "token_usage",
                                 "usage", "cost", "cost_usd", "stop_reason", "outcome")
                                if key in data}
            record["export_keys"] = sorted(data)
        except (ValueError, OSError) as exc:
            record["export_error"] = f"{type(exc).__name__}: {exc}"
    return raw, record


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prompts", type=Path, required=True)
    parser.add_argument("--only", action="append", default=None,
                        help="target key to run, repeatable; default: all")
    parser.add_argument("--out", type=Path,
                        default=EXPERIMENTS / "symbol-repetition-model-validation")
    parser.add_argument("--max-price", type=float, default=0.50,
                        help="per-call price cap in dollars")
    parser.add_argument("--max-turns", type=int, default=1)
    parser.add_argument("--time-limit", type=int, default=240, help="seconds per call")
    parser.add_argument("--model", default=None, help="Vibe model alias")
    parser.add_argument("--dry-run", action="store_true",
                        help="plan the calls without running them")
    args = parser.parse_args(argv)

    out = args.out.resolve()
    try:
        out.relative_to(EXPERIMENTS.resolve())
    except ValueError as exc:
        raise SystemExit("output-must-stay-inside-experiments") from exc

    exported = json.loads(args.prompts.read_text(encoding="utf-8"))
    targets = exported["targets"]
    only = set(args.only or [])
    scratch = SCRATCH
    if scratch.exists():
        shutil.rmtree(scratch)
    workdir = scratch / "work"
    workdir.mkdir(parents=True)

    responses, prompt_hashes, provenance = {}, {}, {
        "tool": "vibe headless (-p --prompt-file --output text)",
        "vibe_version": _vibe_version(),
        "model_alias_requested": args.model,
        "max_price_per_call_usd": args.max_price,
        "max_turns": args.max_turns,
        "time_limit_seconds": args.time_limit,
        "workdir": str(workdir),
        "note": ("real model calls made with the user's authorization; one assistant turn per "
                 "call, default Vibe agent configuration, neutral scratch workdir outside the "
                 "repository so no repo hook, plugin or AGENTS.md contaminates the prompt"),
        "dry_run": bool(args.dry_run),
        "calls": [],
    }

    for key, target in sorted(targets.items()):
        if only and key not in only:
            continue
        responses.setdefault(key, {})
        for arm, entry in sorted(target["arms"].items()):
            slug = f"{key.replace(':', '-')}-{arm}"
            prompt_path = scratch / f"{slug}.txt"
            prompt_path.write_text(entry["prompt"], encoding="utf-8")
            export_dir = out / "real-calls" / slug
            if args.dry_run:
                provenance["calls"].append({"target": key, "arm": arm, "slug": slug,
                                            "status": "planned", "command_prompt_file": str(prompt_path)})
                continue
            raw, record = run_call(prompt_path, workdir, export_dir,
                                   max_price=args.max_price, max_turns=args.max_turns,
                                   time_limit=args.time_limit, model=args.model)
            record.update({"target": key, "arm": arm, "slug": slug})
            prompt_hashes.setdefault(key, {})[arm] = {
                "prompt_sha256": record["prompt_sha256"],
                "prompt_chars": record["prompt_chars"],
                "response_sha256": record["response_sha256"],
                "export_dir": str(export_dir),
            }
            if raw.strip() and record["returncode"] == 0:
                responses[key][arm] = raw
                record["status"] = "answered"
            else:
                record["status"] = "failed"
            provenance["calls"].append(record)
            print(f"{key} {arm}: {record['status']} "
                  f"({record['response_chars']} chars, rc={record['returncode']})", flush=True)

    suffix = "planned" if args.dry_run else "real"
    out.mkdir(parents=True, exist_ok=True)
    responses_path = out / f"responses.{suffix}.json"
    hashes_path = out / f"prompt-hashes.{suffix}.json"
    hashes_path.write_text(json.dumps(prompt_hashes, indent=1, sort_keys=True) + "\n",
                           encoding="utf-8")
    provenance_path = out / f"provenance.{suffix}.json"
    responses_path.write_text(json.dumps(responses, indent=1, sort_keys=True) + "\n",
                             encoding="utf-8")
    provenance_path.write_text(json.dumps(provenance, indent=1, sort_keys=True) + "\n",
                               encoding="utf-8")
    answered = sum(1 for arms in responses.values() for value in arms.values() if value.strip())
    print(json.dumps({"responses": str(responses_path), "provenance": str(provenance_path),
                      "prompt_hashes": str(hashes_path),
                      "answered": answered,
                      "failed": [f"{c['target']}/{c['arm']}" for c in provenance["calls"]
                                 if c["status"] == "failed"]}, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
