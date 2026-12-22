"""Drive authorized real Vibe calls through the existing witness/novelty fold arms.

Every call is independent, like `plugin.sidecall.vibe_call`: no --resume, all tools denied and
TE_SIDECALL=1. The driver adds explicit model/thinking/price/token/time limits and an export dir.
It never fabricates an answer: transport failures, malformed JSON, budget refusal and deadline
refusal are recorded and raised through the study runner. Prompt files, raw responses, exports and
session retention metadata are preserved under experiments/; calls.jsonl is appended after every
call so a later failure cannot erase earlier evidence.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
REPOSITORY = EXPERIMENTS.parent
for _path in (str(REPOSITORY), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import code_memory_novelty_real_scenarios as R
import code_memory_symbol_repetition as S

PREFIX = "Answer with text only; do not call any tool.\n\n"
DEFAULT_MODEL = "mistral-5-0-flash"


class CallRefused(RuntimeError):
    pass


class InvalidResponse(ValueError):
    pass


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def valid_response(raw):
    try:
        payload = json.loads(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        return False
    return (isinstance(payload, dict) and isinstance(payload.get("extractors"), list)
            and isinstance(payload.get("facts"), list))


def build_command(prompt_path, workdir, export_dir, *, model, max_price, max_tokens,
                  time_limit, thinking):
    command = [
        "vibe", "-p", "--prompt-file", str(prompt_path),
        "--output", "text", "--output-dir", str(export_dir),
        "--workdir", str(workdir), "--trust",
        "--enabled-tools", "read_file", "--disabled-tools", "read_file",
        "--max-turns", "1", "--max-price", str(max_price),
        "--max-tokens", str(max_tokens), "--time-limit", str(time_limit),
        "--thinking", thinking,
    ]
    if model:
        command += ["--model", model]
    return command


def _read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def session_context(export_dir):
    """Usage and retained-context evidence from Vibe's own export, never from prompt size."""
    export_dir = Path(export_dir)
    export = _read_json(export_dir / "export.json", {}) or {}
    meta = _read_json(export_dir / "session" / "meta.json", {}) or {}
    breakdown = _read_json(export_dir / "session" / "context-breakdown.json", {}) or {}
    earlier = meta.get("earlier_session_ids") or []
    parent = meta.get("parent_session_id")
    config = export.get("config") or {}
    return {
        "session_id": export.get("session_id") or meta.get("session_id"),
        "earlier_session_ids": earlier,
        "parent_session_id": parent,
        "prior_context_present": bool(earlier or parent),
        "context_tokens": meta.get("context_tokens"),
        "conversation_context_tokens": breakdown.get("conversation"),
        "system_context_tokens": breakdown.get("system"),
        "tool_context_tokens": breakdown.get("tools"),
        "usage": export.get("usage"),
        "cost_usd": export.get("cost_usd"),
        "outcome": export.get("outcome"),
        "stop_reason": export.get("stop_reason"),
        "exit_code": export.get("exit_code"),
        "vibe_version": export.get("vibe_version"),
        "active_model": config.get("active_model"),
        "error_present": bool(export.get("error")),
    }


class RealResponder:
    """One scenario/arm responder; each __call__ is one new real Vibe session."""

    def __init__(self, scenario, policy, out, scratch, *, deadline, budget_usd, started,
                 now=time.monotonic, model=DEFAULT_MODEL, max_price=0.25, max_tokens=12000,
                 time_limit=120, thinking="off", prefix=PREFIX, response_validator=None,
                 raise_on_invalid=True):
        self.scenario, self.policy = scenario, policy
        self.out, self.scratch = Path(out), Path(scratch)
        self.deadline, self.budget_usd = float(deadline), float(budget_usd)
        self.started, self.now = started, now
        self.model, self.max_price = model, float(max_price)
        self.max_tokens, self.time_limit, self.thinking = int(max_tokens), int(time_limit), thinking
        self.prefix = prefix
        self.response_validator = response_validator or valid_response
        self.raise_on_invalid = raise_on_invalid
        self.spent_usd = 0.0
        self.cost_known = True
        self.refused = None
        self.out.mkdir(parents=True, exist_ok=True)

    def _append(self, record):
        with (self.out / "calls.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")

    def _base(self, prompt, index):
        slug = f"{self.scenario}-{self.policy}-call-{index:02d}"
        prompt_path = self.out / "prompts" / f"{slug}.txt"
        export_dir = self.out / "real-calls" / slug
        workdir = self.scratch / "work" / slug
        prompt_path.parent.mkdir(parents=True, exist_ok=True)
        export_dir.mkdir(parents=True, exist_ok=True)
        workdir.mkdir(parents=True, exist_ok=True)
        sent = self.prefix + prompt
        prompt_path.write_text(sent, encoding="utf-8")
        command = build_command(prompt_path, workdir, export_dir, model=self.model,
                                max_price=self.max_price, max_tokens=self.max_tokens,
                                time_limit=self.time_limit, thinking=self.thinking)
        return {
            "schema": "novelty-fold-real-call/v1", "scenario": self.scenario,
            "policy": self.policy, "call_index": index,
            "kind": "shared" if prompt.startswith(S.SHARED_PREFIX) else "native",
            "prompt_sha256": sha(prompt), "sent_prompt_sha256": sha(sent),
            "prompt_chars": len(prompt), "prompt_file": str(prompt_path),
            "export_dir": str(export_dir), "workdir": str(workdir), "command": command,
            "resume_used": "--resume" in command, "te_sidecall": True,
            "started_utc": utcnow(), "raw_response": None, "response_sha256": None,
        }, workdir, export_dir

    def __call__(self, prompt, index):
        record, workdir, export_dir = self._base(prompt, index)
        elapsed = self.now() - self.started
        if elapsed >= self.deadline:
            self.refused = "deadline"
            record.update({"status": "not-run-deadline", "finished_utc": utcnow(),
                           "elapsed_seconds": elapsed})
            self._append(record)
            raise CallRefused("deadline")
        if not self.cost_known:
            self.refused = "unknown-cost"
            record.update({"status": "not-run-unknown-cost", "finished_utc": utcnow()})
            self._append(record)
            raise CallRefused("unknown-cost")
        if self.spent_usd + self.max_price > self.budget_usd:
            self.refused = "budget"
            record.update({"status": "not-run-budget", "finished_utc": utcnow(),
                           "spent_usd": self.spent_usd, "budget_usd": self.budget_usd})
            self._append(record)
            raise CallRefused("budget")
        env = dict(os.environ, TE_SIDECALL="1")
        try:
            completed = subprocess.run(record["command"], capture_output=True, text=True,
                                       timeout=min(self.time_limit + 30, self.deadline - elapsed),
                                       cwd=str(workdir), env=env,
                                       stdin=subprocess.DEVNULL)
            raw = (completed.stdout or "").strip()
            returncode, stderr = completed.returncode, (completed.stderr or "")[-2000:]
        except subprocess.TimeoutExpired as exc:
            raw, returncode, stderr = "", -1, f"TimeoutExpired: {exc}"
        except OSError as exc:
            raw, returncode, stderr = "", -1, f"OSError: {exc}"
        try:
            context = session_context(export_dir) if (export_dir / "export.json").exists() else {}
        except (OSError, ValueError, TypeError):
            context = {}
        record.update(context)
        record.update({"finished_utc": utcnow(), "returncode": returncode,
                       "stderr_tail": stderr, "raw_response": raw or None,
                       "response_sha256": sha(raw) if raw else None,
                       "response_chars": len(raw)})
        if (isinstance(record.get("cost_usd"), (int, float)) and not isinstance(
                record.get("cost_usd"), bool) and math.isfinite(record["cost_usd"])
                and record["cost_usd"] >= 0):
            self.spent_usd += float(record["cost_usd"])
        else:
            self.cost_known = False
            self.refused = "unknown-cost"
        record["spent_usd"] = self.spent_usd if self.cost_known else None
        valid = bool(raw and self.response_validator(raw))
        if returncode == 0 and valid:
            record["status"] = "answered"
            self._append(record)
            return raw
        if returncode != 0:
            record["status"] = "failed"
            self._append(record)
            raise RuntimeError(f"real-call-failed:{returncode}")
        if raw and not valid:
            record["status"] = "invalid-response"
            self._append(record)
            if self.raise_on_invalid:
                raise InvalidResponse("invalid-response")
            return raw
        record["status"] = "failed"
        self._append(record)
        raise RuntimeError(f"real-call-failed:{returncode}")


def result_document(result):
    """JSON-safe arm evidence; raw prompts/responses stay in the responder's call records."""
    fold_by_hash = {call["sha256"]: tick["fold"] for tick in result["ticks"]
                    for call in tick["calls"]}
    calls = [{"call_index": index, "fold": fold_by_hash.get(call["sha256"]),
              "kind": call["kind"], "prompt_sha256": call["sha256"],
              "prompt_chars": call["chars"], "error": call["error"]}
             for index, call in enumerate(result["runner"].calls)]
    stock = []
    for fact in result["cm"].facts.values():
        stock.append({"id": fact.id, "state": fact.state, "claim": fact.claim,
                      "injection": fact.injection, "spec": fact.spec,
                      "firing_rate": fact.firing_rate()})
    adapter = result.get("adapter")
    return {
        "schema": "novelty-fold-real-arm/v1", "policy": result["policy"],
        "public": S.public_result(result), "calls": calls, "stock": stock,
        "presentation_history": adapter.history.stats() if adapter is not None else None,
        "retry_events": adapter.retry.events if adapter is not None else [],
    }


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=EXPERIMENTS / "novelty-fold-real-model")
    parser.add_argument("--only", action="append", choices=R.SCENARIOS)
    parser.add_argument("--deadline-seconds", type=float, default=1500)
    parser.add_argument("--budget-usd", type=float, default=2.0)
    parser.add_argument("--max-price", type=float, default=0.25, help="per-call cap")
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--time-limit", type=int, default=120)
    parser.add_argument("--thinking", default="off")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    try:
        out.relative_to(EXPERIMENTS.resolve())
    except ValueError as exc:
        raise SystemExit("output-must-stay-inside-experiments") from exc
    scratch = Path("/tmp/te-novelty-fold-real") / str(os.getpid())
    scratch.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    manifest = {"schema": "novelty-fold-real-run/v1", "started_utc": utcnow(),
                "protocol": R.protocol(), "model": args.model, "thinking": args.thinking,
                "deadline_seconds": args.deadline_seconds, "budget_usd": args.budget_usd,
                "max_price_per_call_usd": args.max_price, "max_tokens_per_call": args.max_tokens,
                "time_limit_seconds_per_call": args.time_limit, "dry_run": args.dry_run,
                "scratch": str(scratch), "arms": []}
    write_json(out / "run-manifest.json", manifest)
    if args.dry_run:
        manifest["status"] = "planned-no-calls"
        write_json(out / "run-manifest.json", manifest)
        print(json.dumps({"status": manifest["status"], "out": str(out)}, indent=2))
        return 0
    names = args.only or list(R.SCENARIOS)
    stop = None
    spent_usd = 0.0
    for scenario_index, name in enumerate(names):
        sessions = R.build_sessions(name, out / "fixtures" / name)
        policies = list(R.ARMS) if scenario_index % 2 == 0 else list(reversed(R.ARMS))
        for policy in policies:
            arm_out = out / "arms" / f"{name}-{policy}"
            responder = RealResponder(name, policy, arm_out, scratch,
                                      deadline=args.deadline_seconds, budget_usd=args.budget_usd,
                                      started=started, model=args.model,
                                      max_price=args.max_price, max_tokens=args.max_tokens,
                                      time_limit=args.time_limit, thinking=args.thinking)
            responder.spent_usd = spent_usd
            row = {"scenario": name, "policy": policy, "started_utc": utcnow()}
            manifest["arms"].append(row)
            write_json(out / "run-manifest.json", manifest)
            document = None
            try:
                result = S.run_arm(sessions, policy=policy, cadence=R.CADENCE,
                                   responder=responder)
                document = result_document(result)
                row.update({"status": "completed", "calls": len(document["calls"]),
                            "stock": len(document["stock"])})
            except Exception as exc:
                row.update({"status": "arm-error", "error": f"{type(exc).__name__}: {exc}"})
            spent_usd = responder.spent_usd
            if responder.refused:
                row["refused"] = responder.refused
                stop = responder.refused
            row["finished_utc"] = utcnow()
            write_json(out / "run-manifest.json", manifest)
            write_json(arm_out / "arm-result.json", document or {
                "schema": "novelty-fold-real-arm/v1", "policy": policy,
                "error": row.get("error"), "refused": row.get("refused")})
            print(f"{name} {policy}: {row['status']}" +
                  (f" refused={stop}" if stop else ""), flush=True)
            if stop:
                break
        if stop:
            break
    manifest.update({"finished_utc": utcnow(), "status": f"stopped-{stop}" if stop else "completed"})
    write_json(out / "run-manifest.json", manifest)
    print(json.dumps({"status": manifest["status"], "out": str(out)}, indent=2))
    return 0 if not stop else 2


if __name__ == "__main__":
    raise SystemExit(main())
