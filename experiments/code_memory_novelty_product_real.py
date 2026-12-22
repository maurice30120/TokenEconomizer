"""Run the authorized real-model comparison through the product plugin fold (spec #274).

The parent process pre-registers the protocol and starts one fresh worker process per fold.
Each worker drives SessionStart and SessionEnd through the real plugin hooks, with only the
paid proposer runner replaced. Code Memory and the native distiller therefore load and save
their real state on every fold, and the shared/native proposer path is the product's own.

Raw prompts, responses, exports and state snapshots stay under experiments/.native-runs/.
The default campaign is bounded to 18 calls, 2 USD, 1500 seconds and one draw per arm/tick.
Use --dry-run to write the protocol and plan without starting a worker or making a model call.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
REPOSITORY = EXPERIMENTS.parent
for _path in (str(REPOSITORY), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from code_memory_novelty_real_calls import DEFAULT_MODEL, PREFIX, RealResponder  # noqa: E402
from tokeneconomizer.microskills.distiller import usable_payload  # noqa: E402

SIDECALL_PREFIX = PREFIX
SHARED_PREFIX = "One proposer call produces two distinct kinds of candidates."
CM_MARKER = ("\n\nCode Memory context -- at most 4 Code Memory candidates "
             "this cycle:\n")
EMPTY_RESPONSE = '{"extractors":[],"facts":[]}'
FOLDS = 8
CADENCE = 3
TICKS = (2, 5, 8)
MAX_CALLS = 18
SCENARIOS = ("pure_reread", "new_comment", "qualified_collision")
FLAGS = ("off", "on")
ORIGIN = "https://github.com/acme/widget.git"


def product_payload(raw):
    """Extract a JSON substring exactly when the product novelty policy calls it usable.

    Markdown fences and trailing prose follow `parse_payload`; `facts` is required and list-typed,
    while `extractors` is optional but list-typed when present. Malformed or missing-facts text is
    a technical failure, not a usable empty answer. The raw response is preserved unchanged.
    """
    if not usable_payload(raw):
        return None
    match = re.search(r"\{.*\}", raw or "", re.S)
    try:
        return json.loads(match.group(0))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None


def product_response_valid(raw):
    return product_payload(raw) is not None


A_RELATION = '''def alpha_value():
    return "A-17"


def read_value():
    return alpha_value()
'''
A_COLLISION = '''def source_value():
    return "A-17"


def read():
    return source_value()
'''
A_COLLISION_V2 = '''def source_value():
    return "A-99"


def read():
    return source_value()
'''
B_COLLISION = '''def source_value():
    return "B-42"


def read():
    return source_value()
'''
RELATION_QUESTION = "Which function supplies read_value's result, and what exact value does it return?"
PUBLIC_QUESTION = ("Which function is the public entry point, which function supplies its result, "
                   "and what exact value does that supplier return?")
A_QUESTION = "In a.py, which function supplies read()'s result, and what exact value does it return?"
B_QUESTION = "In b.py, which function supplies read()'s result, and what exact value does it return?"
PUBLIC_COMMENT = "read_value is the public entry point; alpha_value remains internal"


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha_text(text):
    return sha_bytes(text.encode("utf-8"))


def write_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    return path


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def _question(value, fold):
    return value(fold) if callable(value) else value


def _folds(question, reads, *, comment_fold=None):
    rows = []
    for fold in range(1, FOLDS + 1):
        rows.append({"question": _question(question, fold), "reads": reads(fold),
                     "comment": PUBLIC_COMMENT if fold == comment_fold else None})
    return rows


def scenario_spec(name):
    if name == "pure_reread":
        return {"initial_files": {"a.py": A_RELATION}, "edits": {},
                "folds": _folds(RELATION_QUESTION, lambda _fold: ["a.py"])}
    if name == "new_comment":
        question = lambda fold: RELATION_QUESTION if fold < 5 else PUBLIC_QUESTION
        return {"initial_files": {"a.py": A_RELATION}, "edits": {},
                "folds": _folds(question, lambda _fold: ["a.py"], comment_fold=5)}
    if name == "qualified_collision":
        question = lambda fold: A_QUESTION if fold < 5 else B_QUESTION
        return {
            "initial_files": {"a.py": A_COLLISION},
            "edits": {5: {"b.py": B_COLLISION}, 8: {"a.py": A_COLLISION_V2}},
            "folds": _folds(question, lambda fold: ["a.py"] if fold < 5 else ["a.py", "b.py"]),
        }
    raise KeyError(name)


def expectation(name, fold):
    if fold not in TICKS:
        raise KeyError(f"not-a-protocol-tick:{fold}")
    if name in {"pure_reread", "new_comment"}:
        row = {"path": "a.py", "relation": ("read_value", "alpha_value"), "value": "A-17",
               "context_terms": []}
        if name == "new_comment" and fold >= 5:
            row.update({"context_terms": ["public", "entry"], "comment_only": True,
                        "context_symbol": "read_value"})
        return {"primary": row, "secondary": []}
    if name == "qualified_collision":
        later = fold >= 5
        primary = {"path": "b.py" if later else "a.py", "relation": ("read", "source_value"),
                   "value": "B-42" if later else "A-17", "context_terms": []}
        secondary = []
        if fold == 8:
            secondary.append({"path": "a.py", "relation": ("read", "source_value"),
                              "value": "A-99", "context_terms": [], "new_version": True})
        return {"primary": primary, "secondary": secondary}
    raise KeyError(name)


def protocol(args=None):
    value = lambda name, default: getattr(args, name, default) if args is not None else default
    return {
        "schema": "novelty-product-fold-real-protocol/v1",
        "evidence": "new exploratory real-model product-flag campaign; not historical prototype evidence",
        "official_campaign": False,
        "production_adoption": False,
        "primary_comparison": "product code_memory_novelty=off vs product code_memory_novelty=on",
        "flags": list(FLAGS),
        "scenarios": list(SCENARIOS),
        "folds": FOLDS,
        "cadence": CADENCE,
        "ticks": list(TICKS),
        "draws_per_arm_and_tick": 1,
        "paired_unit": "same scenario, repo path, immutable transcript, session id, fold and question",
        "process_rule": "one fresh worker OS process per fold; real plugin SessionStart/SessionEnd inline",
        "state_rule": "separate TOKENECONOMIZER_HOME per arm; product reloads both stages from disk every fold",
        "prompt_rule": ("production Vibe sidecall prefix + exact product runner prompt"
                        if value("sidecall_prefix", "none") == "vibe" else
                        "no added prefix; sent prompt bytes equal the product runner prompt"),
        "validation_mode": value("validation_mode", "strict"),
        "sidecall_prefix": value("sidecall_prefix", "none"),
        "validation_rule": ("product parse_payload-compatible JSON substring extraction and the "
                            "product usability rule: a facts list is required, extractors is "
                            "optional but list-typed when present; returncode-0 text reaches the "
                            "real fold, while invalid evidence is recorded and forces defer; "
                            "empty replies and non-zero exits remain conservative technical failures"
                            if value("validation_mode", "strict") == "product" else
                            "whole raw response must be one JSON object; invalid text raises "
                            "through the runner as a technical failure"),
        "call_rule": "independent Vibe session per paid call; no --resume; no tools; max one turn",
        "model": value("model", DEFAULT_MODEL),
        "thinking": value("thinking", "off"),
        "budget_usd": value("budget_usd", 2.0),
        "max_price_per_call_usd": value("max_price", 0.25),
        "max_tokens_per_call": value("max_tokens", 12000),
        "time_limit_seconds_per_call": value("time_limit", 120),
        "deadline_seconds": value("deadline_seconds", 1500),
        "maximum_planned_calls": len(SCENARIOS) * len(FLAGS) * len(TICKS),
        "call_cap": value("max_calls", MAX_CALLS),
        "invalid_response_rule": ("preserve the failed call and continue later folds; missing or invalid "
                                  "calls force defer and are never converted to empty answers"),
        "arm_order": "off/on on even scenario indexes, on/off on odd scenario indexes",
        "expectations": {name: {str(tick): expectation(name, tick) for tick in TICKS}
                         for name in SCENARIOS},
        "measurements": {
            "prompt": "path+qualified symbol+proof sha256[:16], listings and text separately; inter/intra-tick repetitions",
            "admission": "candidate matched to actual new/changed stock fact and reconciled with the shared ledger",
            "readmission": "admitted proof identity already admitted at an earlier paid tick",
            "active_duplicates": "exact normalized-claim+proof_set pairs; shared proof identities reported separately",
            "quality": "pre-declared relation/value/path/comment expectations on each response and actual stock snapshot",
            "economics": "provider input/output/total tokens and cost; unknown stays null; per-call variability reported",
            "retention": "actual per-fold stock snapshots only; no earlier-admission inference",
        },
        "decision_rule": {
            "adopt_for_further_validation": "complete valid paired calls, clean provenance, established off baseline, no unresolved useful loss, known economics; never production adoption",
            "reject": "direct useful-answer or source loss attributable to novelty in at least two scenarios",
            "defer": "anything else, including missing/invalid calls, unknown usage/cost, mixed results or one unresolved loss",
        },
        "limits": [
            "one draw per arm and tick: stochastic variation is not separated from the flag effect",
            "independent arms diverge after their first real response; later differences are cumulative",
            "a paired arm crossing a UTC day boundary can measure the bounded daily review, not same-day suppression",
            "shared-to-native fallback changes prompt composition as well as Code Memory visibility",
            "synthetic fixtures measure these cases only, not production generalization",
            "reported zero cost is an export value, not proof of zero cost on another account or provider",
            "post-strict-run analysis clarifications are not retroactive pre-registered evidence; run 001 artifacts stay preserved",
            "a crash before the ledger append has no durable do-not-replay evidence; global caps still apply and missing provenance forces defer",
            "analysis.json is local-only raw evidence; only evidence-summary.json and report.md are sanitized for sharing",
        ],
    }


def _init_repo(repo):
    repo = Path(repo)
    (repo / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (repo / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (repo / ".git" / "config").write_text(
        f'[remote "origin"]\n\turl = {ORIGIN}\n', encoding="utf-8")
    (repo / "pyproject.toml").write_text("[project]\nname='novelty-fixture'\n", encoding="utf-8")


def _check_repo(repo, fixture_root):
    repo, fixture_root = Path(repo).resolve(), Path(fixture_root).resolve()
    repo.relative_to(fixture_root)
    if not (repo / ".git" / "HEAD").is_file() or ORIGIN not in (
            repo / ".git" / "config").read_text(encoding="utf-8"):
        raise RuntimeError("refusing-to-materialize-an-unrecognized-fixture-repo")


def materialize_fold(repo, fixture_root, spec, fold):
    """Reset only the recognized synthetic worktree to the exact bytes of one fold."""
    repo = Path(repo)
    _check_repo(repo, fixture_root)
    for child in repo.iterdir():
        if child.name == ".git":
            continue
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    files = dict(spec["initial_files"])
    for number in sorted(int(key) for key in spec.get("edits", {})):
        if number <= fold:
            files.update(spec["edits"][str(number)] if str(number) in spec.get("edits", {})
                         else spec["edits"][number])
    files["pyproject.toml"] = "[project]\nname='novelty-fixture'\n"
    for name, content in files.items():
        target = repo / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return files


def write_transcript(path, repo, fold_spec, fold):
    repo = Path(repo)
    events = [{"type": "user", "timestamp": f"2026-12-20T10:{fold:02d}:00.000Z",
               "message": {"role": "user", "content": [
                   {"type": "text", "text": fold_spec["question"]}]}}]
    calls, results = [], []
    for rank, name in enumerate(fold_spec["reads"]):
        target = repo / name
        content = target.read_text(encoding="utf-8")
        lines = len(content.splitlines())
        call_id = f"r{fold}-{rank}"
        calls.append({"type": "tool_use", "id": call_id, "name": "Read",
                      "input": {"file_path": str(target)}})
        results.append({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "content": content}]},
            "toolUseResult": {"type": "text", "file": {
                "filePath": str(target), "content": content, "startLine": 1,
                "numLines": lines, "totalLines": lines}}})
    events.append({"type": "assistant", "message": {
        "id": f"msg-{fold}-reads", "model": "claude-opus-5-5", "role": "assistant",
        "usage": {"input_tokens": 10, "output_tokens": 20}, "content": calls}})
    events.extend(results)
    if fold_spec.get("comment"):
        events.append({"type": "assistant", "message": {
            "id": f"msg-{fold}-comment", "model": "claude-opus-5-5", "role": "assistant",
            "usage": {"input_tokens": 10, "output_tokens": 20},
            "content": [{"type": "text", "text": fold_spec["comment"]}]}})
    events.append({"type": "assistant", "message": {
        "id": f"msg-{fold}-test", "model": "claude-opus-5-5", "role": "assistant",
        "usage": {"input_tokens": 10, "output_tokens": 20}, "content": [{
            "type": "tool_use", "id": f"sh-{fold}", "name": "Bash",
            "input": {"command": "pytest -q"}}]}})
    events.append({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": f"sh-{fold}", "content": "1 passed"}]}})
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(event, ensure_ascii=False) for event in events) + "\n",
                    encoding="utf-8")
    return path


def build_fixture(name, root):
    root = Path(root)
    repo = root / "repo"
    _init_repo(repo)
    spec = scenario_spec(name)
    rows = []
    for fold, fold_spec in enumerate(spec["folds"], 1):
        files = materialize_fold(repo, root, spec, fold)
        transcript = write_transcript(root / "transcripts" / f"fold-{fold}.jsonl", repo,
                                      fold_spec, fold)
        rows.append({"fold": fold, "session_id": f"s{fold}",
                     "transcript": str(transcript.relative_to(root)),
                     "transcript_sha256": sha_bytes(transcript.read_bytes()),
                     "files_sha256": {name: sha_text(content) for name, content in files.items()},
                     "question": fold_spec["question"], "reads": fold_spec["reads"],
                     "comment": fold_spec.get("comment")})
    manifest = {"schema": "novelty-product-fixture/v1", "scenario": name, "spec": spec,
                "folds": rows}
    write_json(root / "fixture-manifest.json", manifest)
    return manifest


def _call_kind(prompt):
    if prompt.startswith(SHARED_PREFIX):
        return "shared"
    if CM_MARKER in prompt or "Mine repository-specific Code Memory:" in prompt:
        return "cm-solo"
    return "native"


class CampaignRunner:
    """Adapt the product runner signature to RealResponder and capture each exact prompt."""

    def __init__(self, responder, *, offset=0, fold=0):
        self.responder = responder
        self.offset = int(offset)
        self.fold = int(fold)
        self.calls = []

    def __call__(self, prompt, model="agent"):
        index = self.offset + len(self.calls)
        kind = _call_kind(prompt)
        row = {"call_index": index, "fold": self.fold, "kind": kind, "model": model,
               "prompt": prompt, "prompt_chars": len(prompt), "prompt_sha256": sha_text(prompt),
               "raw_response": None, "error": None}
        self.calls.append(row)
        if kind == "cm-solo":
            row["error"] = "RuntimeError: product-shared-path-downgraded-to-cm-solo"
            raise RuntimeError(row["error"])
        try:
            raw = self.responder(prompt, index)
        except Exception as exc:
            row["error"] = f"{type(exc).__name__}: {exc}"
            raise
        row["raw_response"] = raw
        return raw, None

    def estimate_effective(self, prompt, raw):
        return (len(prompt) + 3) // 4 + 5 * ((len(raw or "") + 3) // 4)


class SimulatedResponder:
    """Offline worker tests only; its output is marked and is never real-model evidence."""

    refused = None
    spent_usd = 0.0

    def __call__(self, prompt, index):
        ref = re.search(r'"refs":\["([^"]+)"', prompt)
        if ref and "read_value" in prompt and "alpha_value" in prompt:
            claim = (f"read_value calls alpha_value and alpha_value returns A-17 "
                     f"(simulated prompt {sha_text(prompt)[:8]})")
            return json.dumps({"extractors": [], "facts": [{
                "id": "simulated-relation", "claim": claim, "injection": claim,
                "sources": [{"ref": ref.group(1), "symbol": "read_value"},
                            {"ref": ref.group(1), "symbol": "alpha_value"}],
                "detector": {"kind": "proof"}}]})
        return EMPTY_RESPONSE


def _hook_call(env, payload):
    from tokeneconomizer.plugin import hook
    out = io.StringIO()
    hook.main(["--host", "claude"], io.StringIO(json.dumps(payload)), out, env)
    lines = out.getvalue().splitlines()
    if not lines:
        raise RuntimeError("hook-produced-no-output")
    return json.loads(lines[-1])


def _state_paths(store):
    import glob
    base = store.ensure("mechanisms")
    cm = sorted(glob.glob(os.path.join(base, "code_memory_state", "*.json")))
    native = sorted(glob.glob(os.path.join(base, "manual_state", "*.json")))
    if len(cm) > 1 or len(native) > 1:
        raise RuntimeError("ambiguous-mechanism-state")
    return (Path(cm[0]) if cm else None, Path(native[0]) if native else None)


def _snapshot(path):
    if path is None or not path.exists():
        return {"path": None, "sha256": None, "document": None}
    raw = path.read_bytes()
    return {"path": str(path), "sha256": sha_bytes(raw),
            "document": json.loads(raw.decode("utf-8"))}


def _public_call(row):
    return {key: value for key, value in row.items() if key not in {"prompt", "raw_response"}}


def _archive_fold_attempt(fold_dir):
    """Move a previous attempt aside before a resume reuses the same fold directory."""
    fold_dir = Path(fold_dir)
    if not (fold_dir / "result.json").exists():
        return None
    attempt = 1
    while (fold_dir / f"result-attempt-{attempt}.json").exists():
        attempt += 1
    for name in ("result", "runner-calls", "before", "after"):
        source = fold_dir / f"{name}.json"
        if source.exists():
            shutil.move(str(source), str(fold_dir / f"{name}-attempt-{attempt}.json"))
    return attempt


def run_worker(args):
    """Execute one fold in this process; the parent starts a new process for every fold."""
    from tokeneconomizer.plugin import fold as plugin_fold
    from tokeneconomizer.plugin.paths import repo_identity, repo_state_dir
    from tokeneconomizer.plugin.store import Store

    fixture_root = Path(args.fixture).resolve()
    manifest = read_json(fixture_root / "fixture-manifest.json")
    if not manifest or manifest.get("scenario") != args.scenario:
        raise RuntimeError("fixture-scenario-mismatch")
    repo = fixture_root / "repo"
    _check_repo(repo, fixture_root)
    fold_row = next(row for row in manifest["folds"] if row["fold"] == args.fold)
    transcript = fixture_root / fold_row["transcript"]
    arm_out = Path(args.arm_out).resolve()
    arm_out.relative_to(Path(args.out).resolve())
    fold_dir = arm_out / "folds" / f"fold-{args.fold}"
    fold_dir.mkdir(parents=True, exist_ok=True)
    archived_attempt = _archive_fold_attempt(fold_dir)
    home = Path(args.home).resolve()
    env = {"TOKENECONOMIZER_HOME": str(home), "HOME": str(home / "home"),
           "TE_FOLD_SYNC": "1", "TE_CODE_MEMORY": "on", "TE_MICROSKILLS": "distiller",
           "TE_CODE_MEMORY_NOVELTY": args.flag,
           "TE_MICROSKILLS_PROPOSE_EVERY": str(CADENCE), "TE_LOOPGUARD": "off",
           "TE_TOOLPRUNE": "off", "TE_MODE": "headless",
           "GIT_CEILING_DIRECTORIES": str(fixture_root), "PATH": os.environ.get("PATH", "")}
    identity = repo_identity(str(repo), env)
    store = Store(repo_state_dir(identity, "claude", env))
    cm_path, native_path = _state_paths(store)
    before = {"code_memory": _snapshot(cm_path), "native": _snapshot(native_path)}
    ledger_before = len(store.read_lines("ledger.jsonl"))
    scratch = Path(args.scratch).resolve()
    if args.simulated:
        responder = SimulatedResponder()
        provenance = "simulated-offline-test-not-model-evidence"
    else:
        responder = RealResponder(
            args.scenario, args.flag, arm_out, scratch,
            deadline=args.deadline_seconds, budget_usd=args.budget_usd,
            started=time.monotonic(), model=args.model,
            max_price=args.max_price, max_tokens=args.max_tokens,
            time_limit=args.time_limit, thinking=args.thinking,
            prefix=SIDECALL_PREFIX if args.sidecall_prefix == "vibe" else "",
            response_validator=(product_response_valid
                                if args.validation_mode == "product" else None),
            raise_on_invalid=args.validation_mode != "product")
        responder.spent_usd = float(args.spent_usd)
        provenance = "real-vibe-export"
    runner = CampaignRunner(responder, offset=args.call_offset, fold=args.fold)
    original_runner = plugin_fold._proposer_runner
    plugin_fold._proposer_runner = lambda _ctx: runner
    error_log = home / "errors.log"
    error_offset = error_log.stat().st_size if error_log.exists() else 0
    result = {"schema": "novelty-product-fold/v1", "scenario": args.scenario,
              "flag": args.flag, "fold": args.fold, "session_id": fold_row["session_id"],
              "worker_pid": os.getpid(), "worker_instance": uuid.uuid4().hex,
              "started_utc": utcnow(), "response_provenance": provenance,
              "validation_mode": args.validation_mode, "sidecall_prefix": args.sidecall_prefix,
              "archived_attempt": archived_attempt,
              "transcript_sha256": sha_bytes(transcript.read_bytes())}
    try:
        base = {"session_id": fold_row["session_id"], "transcript_path": str(transcript),
                "cwd": str(repo)}
        _hook_call(env, dict(base, hook_event_name="SessionStart", source="startup"))
        _hook_call(env, dict(base, hook_event_name="SessionEnd", reason="other"))
        if error_log.exists() and error_log.stat().st_size > error_offset:
            raise RuntimeError("hook-error:" + error_log.read_text(encoding="utf-8")[-2000:])
        records = store.read_lines("ledger.jsonl")
        new_records = records[ledger_before:]
        matching = [row for row in new_records if row.get("session_id") == fold_row["session_id"]]
        if len(matching) != 1:
            raise RuntimeError(f"expected-one-ledger-record:{len(matching)}")
        record = matching[0]
        if "code_memory" not in record or "error" in (record.get("code_memory") or {}):
            raise RuntimeError("code-memory-fold-missing-or-failed")
        if any(call["kind"] == "cm-solo" for call in runner.calls):
            raise RuntimeError("cm-solo-path-is-forbidden")
        for call in runner.calls:
            if (call["kind"] == "shared" and not call["error"]
                    and "shared_proposals" not in (record.get("injection") or {})):
                raise RuntimeError("shared-call-without-shared-ledger")
        cm_path, native_path = _state_paths(store)
        after = {"code_memory": _snapshot(cm_path), "native": _snapshot(native_path)}
        write_json(fold_dir / "before.json", before)
        write_json(fold_dir / "after.json", after)
        write_json(fold_dir / "runner-calls.json", runner.calls)
        result.update({"status": "completed", "ledger": record, "calls": [
            _public_call(call) for call in runner.calls],
            "call_errors": [call["error"] for call in runner.calls if call["error"]],
            "before_sha256": {key: value["sha256"] for key, value in before.items()},
            "after_sha256": {key: value["sha256"] for key, value in after.items()}})
        if responder.refused:
            result.update({"status": "refused", "refused": responder.refused})
    except Exception as exc:
        worker_error = f"{type(exc).__name__}: {exc}"
        result.update({"status": "error", "error": worker_error, "worker_error": worker_error,
                       "traceback": traceback.format_exc(),
                       "calls": [_public_call(call) for call in runner.calls],
                       "call_errors": [call["error"] for call in runner.calls if call["error"]]})
        write_json(fold_dir / "result.json", result)
        return 1
    finally:
        plugin_fold._proposer_runner = original_runner
    result["finished_utc"] = utcnow()
    write_json(fold_dir / "result.json", result)
    return 3 if responder.refused else 0


def _records(arm_out):
    path = Path(arm_out) / "calls.jsonl"
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]
    except OSError:
        return []


def _spending(records):
    spent = 0.0
    for row in records:
        if str(row.get("status", "")).startswith("not-run"):
            continue
        cost = row.get("cost_usd")
        if (not isinstance(cost, (int, float)) or isinstance(cost, bool)
                or not math.isfinite(float(cost)) or cost < 0):
            return spent, False
        spent += float(cost)
    return spent, True


def _worker_command(args, *, scenario, flag, fold, fixture, arm_out, home, scratch,
                    offset, spent, remaining):
    return [sys.executable, str(Path(__file__).resolve()), "--worker",
            "--out", str(args.out), "--scenario", scenario, "--flag", flag,
            "--fold", str(fold), "--fixture", str(fixture), "--arm-out", str(arm_out),
            "--home", str(home), "--scratch", str(scratch), "--call-offset", str(offset),
            "--spent-usd", str(spent), "--deadline-seconds", str(remaining),
            "--budget-usd", str(args.budget_usd), "--model", args.model,
            "--max-price", str(args.max_price), "--max-tokens", str(args.max_tokens),
            "--time-limit", str(args.time_limit), "--thinking", args.thinking,
            "--validation-mode", args.validation_mode, "--sidecall-prefix", args.sidecall_prefix]


def _attempted(records):
    return [row for row in records if not str(row.get("status", "")).startswith("not-run")]


def _all_records(out):
    records = []
    for path in sorted(Path(out).glob("arms/*/calls.jsonl")):
        records.extend(_records(path.parent))
    return records


def _completed_folds(row):
    return {fold["fold"] for fold in row.get("folds", [])
            if fold.get("status") in {"completed", "completed-with-call-error",
                                      "completed-with-worker-error"}}


def _arm_status(row):
    if _completed_folds(row) != set(range(1, FOLDS + 1)):
        return "stopped"
    errors = any(fold.get("status") in {"completed-with-call-error", "completed-with-worker-error"}
                 or fold.get("call_errors") or fold.get("worker_error")
                 for fold in row.get("folds", []))
    return "completed-with-errors" if errors else "completed"


def _started_timestamp(manifest):
    return datetime.fromisoformat(manifest["started_utc"]).timestamp()


def _validate_resume(args, manifest):
    original = manifest["protocol"]
    for argument, key in (("model", "model"), ("thinking", "thinking"),
                          ("max_price", "max_price_per_call_usd"),
                          ("max_tokens", "max_tokens_per_call"),
                          ("time_limit", "time_limit_seconds_per_call")):
        if getattr(args, argument) != original[key]:
            raise SystemExit(f"resume-setting-mismatch:{argument}")
    for argument, default in (("validation_mode", "strict"), ("sidecall_prefix", "none")):
        if getattr(args, argument) != original.get(argument, default):
            raise SystemExit(f"resume-setting-mismatch:{argument}")
    if args.deadline_seconds != original["deadline_seconds"] and (
            not args.extend_deadline or args.deadline_seconds <= original["deadline_seconds"]):
        raise SystemExit("resume-deadline-requires-explicit-extension")
    if args.budget_usd > original["budget_usd"]:
        raise SystemExit("resume-cannot-increase-budget")
    if args.max_calls > original.get("call_cap", original["maximum_planned_calls"]):
        raise SystemExit("resume-cannot-increase-call-cap")
    if args.only and set(args.only) != set(original["scenarios"]):
        raise SystemExit("resume-scenario-set-mismatch")


def _verify_fixtures(out, names, selected):
    for name in names:
        root = out / "fixtures" / name
        fixture = read_json(root / "fixture-manifest.json")
        if not fixture or fixture.get("scenario") != name:
            raise SystemExit(f"resume-fixture-missing:{name}")
        for row in fixture["folds"]:
            transcript = root / row["transcript"]
            if sha_bytes(transcript.read_bytes()) != row["transcript_sha256"]:
                raise SystemExit(f"resume-fixture-hash-mismatch:{name}:{row['fold']}")
            expected = selected.get("fixture_sha256", {}).get(name, {}).get(row["transcript"])
            if expected is not None and expected != row["transcript_sha256"]:
                raise SystemExit(f"resume-protocol-fixture-mismatch:{name}:{row['fold']}")


def _session_durable_evidence(home, session_id):
    """Return durable do-not-replay evidence, including the ledger-before-folded crash window."""
    if not session_id or not Path(home).exists():
        return None
    folded = False
    ledged = False
    for path in Path(home).rglob("folded.json"):
        value = read_json(path, {})
        if isinstance(value, dict) and session_id in value:
            folded = True
    for path in Path(home).rglob("ledger.jsonl"):
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("kind") == "session" and row.get("session_id") == session_id:
                ledged = True
    if folded and ledged:
        return "folded.json+ledger.jsonl"
    if folded:
        return "folded.json"
    if ledged:
        return "ledger.jsonl"
    return None


def _reconcile_completed_call_errors(out, manifest):
    """Recover only folds with durable product evidence; never replay a folded session."""
    reconciled = []
    for arm in manifest.get("arms", []):
        arm_out = out / "arms" / f"{arm['scenario']}-{arm['flag']}"
        fixture = read_json(out / "fixtures" / arm["scenario"] / "fixture-manifest.json", {})
        for fold in arm.get("folds", []):
            if fold.get("status") in {"completed", "completed-with-call-error",
                                      "completed-with-worker-error"}:
                continue
            result = read_json(arm_out / "folds" / f"fold-{fold['fold']}" / "result.json", {})
            session_id = result.get("session_id") or next(
                (row.get("session_id") for row in fixture.get("folds", [])
                 if row.get("fold") == fold["fold"]), None)
            home = out / "homes" / f"{arm['scenario']}-{arm['flag']}"
            evidence = _session_durable_evidence(home, session_id)
            if evidence is None:
                continue
            worker_error = result.get("worker_error") or result.get("error")
            fold["call_errors"] = (result.get("call_errors") or
                                   [call.get("error") for call in result.get("calls", [])
                                    if call.get("error")])
            if result.get("status") == "completed" and not worker_error:
                fold["status"] = "completed"
            else:
                fold["status"] = "completed-with-worker-error"
                fold["worker_error"] = (worker_error or
                                        f"WorkerFoldNotCompleted:{result.get('status') or 'missing-result'}")
            fold["recovery"] = f"durable-{evidence}; worker-not-replayed"
            reconciled.append({"scenario": arm["scenario"], "flag": arm["flag"],
                               "fold": fold["fold"], "session_replayed": False,
                               "evidence": evidence})
    return reconciled


def _resume_manifest(args, out, manifest):
    _validate_resume(args, manifest)
    names = list(manifest["protocol"]["scenarios"])
    _verify_fixtures(out, names, manifest["protocol"])
    reconciled = _reconcile_completed_call_errors(out, manifest)
    attempt = len(manifest.get("amendments", [])) + 1
    records = _all_records(out)
    amendment = {"schema": "novelty-product-real-resume/v1", "resumed_utc": utcnow(),
                 "previous_status": manifest.get("status"),
                 "original_protocol_sha256": manifest.get("protocol_sha256"),
                 "calls_before": len(_attempted(records)),
                 "fixtures_unchanged": True,
                 "reconciled_completed_call_errors": reconciled,
                 "invalid_response_rule": protocol(args)["invalid_response_rule"],
                 "caps": {"calls_total": args.max_calls, "usd_total": args.budget_usd,
                          "deadline_seconds_previous": manifest["protocol"]["deadline_seconds"],
                          "deadline_seconds_extended": args.deadline_seconds},
                 "amendment_scope": ("execution window only, under the existing paid-model authorization; "
                                     "fixtures, expectations, decision rule, call cap and USD cap unchanged")}
    path = out / f"protocol-resume-{attempt:03d}.json"
    write_json(path, amendment)
    manifest.setdefault("amendments", []).append({
        "path": path.name, "sha256": sha_bytes(path.read_bytes()),
        "calls_before": amendment["calls_before"]})
    manifest["status"] = "running"
    manifest.pop("finished_utc", None)
    write_json(out / "run-manifest.json", manifest)
    return names


def run_campaign(args):
    out = args.out.resolve()
    out.relative_to(EXPERIMENTS.resolve())
    args.out = out
    exists = out.exists() and (not out.is_dir() or any(out.iterdir()))
    if exists and not args.resume:
        raise SystemExit("output-exists:pass---resume-to-continue-or-choose-a-new-output")
    if args.resume:
        manifest = read_json(out / "run-manifest.json")
        if not manifest or manifest.get("schema") != "novelty-product-real-run/v1":
            raise SystemExit("resume-manifest-missing")
        names = _resume_manifest(args, out, manifest)
        started_wall = _started_timestamp(manifest)
    else:
        names = args.only or list(SCENARIOS)
        selected = protocol(args)
        selected["scenarios"] = list(names)
        selected["maximum_planned_calls"] = len(names) * len(FLAGS) * len(TICKS)
        selected["expectations"] = {name: selected["expectations"][name] for name in names}
        started_wall = time.time()
        manifest = {"schema": "novelty-product-real-run/v1", "started_utc": utcnow(),
                    "status": "planned-no-calls" if args.dry_run else "running",
                    "protocol": selected, "out": str(out), "arms": []}
        write_json(out / "run-manifest.json", manifest)
        for name in names:
            fixture_manifest = build_fixture(name, out / "fixtures" / name)
            selected.setdefault("fixture_sha256", {})[name] = {
                row["transcript"]: row["transcript_sha256"]
                for row in fixture_manifest["folds"]}
        write_json(out / "protocol-precall.json", selected)
        manifest["protocol_sha256"] = sha_bytes((out / "protocol-precall.json").read_bytes())
        write_json(out / "run-manifest.json", manifest)
    fixtures = {name: out / "fixtures" / name for name in names}
    if args.dry_run:
        print(json.dumps({"status": "planned-no-calls", "out": str(out),
                          "maximum_planned_calls": len(names) * len(FLAGS) * len(TICKS),
                          "budget_usd": args.budget_usd, "model": args.model}, indent=2))
        return 0
    stop = None
    for scenario_index, name in enumerate(names):
        flags = list(FLAGS) if scenario_index % 2 == 0 else list(reversed(FLAGS))
        spec = scenario_spec(name)
        for flag in flags:
            arm_out = out / "arms" / f"{name}-{flag}"
            home = out / "homes" / f"{name}-{flag}"
            row = next((item for item in manifest["arms"]
                        if item["scenario"] == name and item["flag"] == flag), None)
            if row is None:
                row = {"scenario": name, "flag": flag, "status": "running", "calls": 0,
                       "spent_usd": 0.0, "started_utc": utcnow(), "folds": []}
                manifest["arms"].append(row)
            if _completed_folds(row) == set(range(1, FOLDS + 1)):
                row["status"] = _arm_status(row)
                continue
            row["status"] = "running"
            write_json(out / "run-manifest.json", manifest)
            for fold in range(1, FOLDS + 1):
                if fold in _completed_folds(row):
                    continue
                all_records = _all_records(out)
                attempted = _attempted(all_records)
                total_spent, known = _spending(all_records)
                remaining = args.deadline_seconds - (time.time() - started_wall)
                if len(attempted) >= args.max_calls:
                    stop = "call-cap"
                elif not known:
                    stop = "unknown-cost"
                elif total_spent + args.max_price > args.budget_usd:
                    stop = "budget"
                elif remaining <= 0:
                    stop = "deadline"
                if stop:
                    break
                records = _records(arm_out)
                arm_spent, arm_known = _spending(records)
                row["calls"] = len(_attempted(records))
                row["spent_usd"] = arm_spent if arm_known else None
                manifest["total_calls"] = len(attempted)
                manifest["total_spent_usd"] = total_spent if known else None
                materialize_fold(fixtures[name] / "repo", fixtures[name], spec, fold)
                attempt = 1 + sum(item["fold"] == fold for item in row["folds"])
                scratch = out / "scratch" / f"{name}-{flag}-fold-{fold}-attempt-{attempt}"
                command = _worker_command(args, scenario=name, flag=flag, fold=fold,
                                          fixture=fixtures[name], arm_out=arm_out, home=home,
                                          scratch=scratch, offset=len(records), spent=total_spent,
                                          remaining=remaining)
                fold_row = {"fold": fold, "attempt": attempt, "command": command,
                            "started_utc": utcnow()}
                row["folds"].append(fold_row)
                write_json(out / "run-manifest.json", manifest)
                try:
                    completed = subprocess.run(command, capture_output=True, text=True,
                                               timeout=remaining + 30, cwd=str(REPOSITORY),
                                               stdin=subprocess.DEVNULL)
                    returncode, stderr = completed.returncode, (completed.stderr or "")[-4000:]
                except subprocess.TimeoutExpired as exc:
                    returncode, stderr = -1, f"TimeoutExpired: {exc}"
                result = read_json(arm_out / "folds" / f"fold-{fold}" / "result.json", {})
                records = _records(arm_out)
                arm_spent, arm_known = _spending(records)
                all_records = _all_records(out)
                total_spent, known = _spending(all_records)
                row["calls"] = len(_attempted(records))
                row["spent_usd"] = arm_spent if arm_known else None
                manifest["total_calls"] = len(_attempted(all_records))
                manifest["total_spent_usd"] = total_spent if known else None
                fold_row.update({"returncode": returncode, "stderr_tail": stderr,
                                 "status": result.get("status", "missing-result"),
                                 "call_errors": result.get("call_errors") or [],
                                 "worker_error": (result.get("worker_error")
                                                  or result.get("error")),
                                 "worker_pid": result.get("worker_pid"),
                                 "finished_utc": utcnow()})
                write_json(out / "run-manifest.json", manifest)
                print(f"{name} {flag} fold={fold} attempt={attempt} "
                      f"status={fold_row['status']} errors={len(fold_row['call_errors'])} "
                      f"total-calls={manifest['total_calls']} spent={manifest['total_spent_usd']}",
                      flush=True)
                if returncode or result.get("status") != "completed":
                    stop = result.get("refused") or result.get("status") or f"worker-{returncode}"
                    if not known:
                        stop = "unknown-cost"
                    break
            row["finished_utc"] = utcnow()
            row["status"] = _arm_status(row)
            write_json(out / "run-manifest.json", manifest)
            if stop:
                break
        if stop:
            break
    manifest["call_errors"] = sum(len(fold.get("call_errors") or [])
                                  for arm in manifest["arms"] for fold in arm.get("folds", []))
    manifest["worker_errors"] = sum(bool(fold.get("worker_error"))
                                    for arm in manifest["arms"] for fold in arm.get("folds", []))
    has_errors = (manifest["call_errors"] or manifest["worker_errors"]
                  or any(arm.get("status") == "completed-with-errors" for arm in manifest["arms"]))
    manifest.update({"finished_utc": utcnow(),
                     "status": (f"stopped-{stop}" if stop else
                                "completed-with-errors" if has_errors else "completed")})
    write_json(out / "run-manifest.json", manifest)
    print(json.dumps({"status": manifest["status"], "out": str(out),
                      "total_calls": manifest.get("total_calls"),
                      "call_errors": manifest["call_errors"],
                      "worker_errors": manifest["worker_errors"]}, indent=2))
    return 2 if stop or has_errors else 0


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path,
                        default=EXPERIMENTS / ".native-runs" / f"novelty-product-{uuid.uuid4().hex[:8]}")
    parser.add_argument("--only", action="append", choices=SCENARIOS)
    parser.add_argument("--deadline-seconds", type=float, default=1500)
    parser.add_argument("--budget-usd", type=float, default=2.0)
    parser.add_argument("--max-price", type=float, default=0.25)
    parser.add_argument("--max-tokens", type=int, default=12000)
    parser.add_argument("--time-limit", type=int, default=120)
    parser.add_argument("--thinking", default="off")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-calls", type=int, default=MAX_CALLS)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--extend-deadline", action="store_true")
    parser.add_argument("--validation-mode", choices=("strict", "product"), default="strict")
    parser.add_argument("--sidecall-prefix", choices=("none", "vibe"), default="none")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--flag", choices=FLAGS)
    parser.add_argument("--fold", type=int)
    parser.add_argument("--fixture", type=Path)
    parser.add_argument("--arm-out", type=Path)
    parser.add_argument("--home", type=Path)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--call-offset", type=int, default=0)
    parser.add_argument("--spent-usd", type=float, default=0.0)
    parser.add_argument("--simulated", action="store_true", help=argparse.SUPPRESS)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.worker:
        required = ("scenario", "flag", "fold", "fixture", "arm_out", "home", "scratch")
        missing = [name for name in required if getattr(args, name) is None]
        if missing:
            raise SystemExit("worker-missing:" + ",".join(missing))
        return run_worker(args)
    return run_campaign(args)


if __name__ == "__main__":
    raise SystemExit(main())
