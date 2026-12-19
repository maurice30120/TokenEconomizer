"""Deterministic analysis of real novelty/fold arms; no model or network call.

Scoring uses the pre-declared fixtures in `code_memory_novelty_real_scenarios`. A native fallback
is `cm-not-asked`, not a failed CM answer. Product stock retention, model-session retention,
citations, admission, provider usage and cost are separate evidence channels.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
for _path in (str(EXPERIMENTS.parent), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import code_memory_novelty_real_scenarios as R

CALL_ROOTS = ("call", "invoke", "delegate", "return", "obtain", "get", "fetch", "use")
SUPPLY_ROOTS = ("supply", "provide", "feed")
QUALITY_FIELDS = ("correct_relation", "exact_value", "context_correct", "correct_answer",
                  "source_completeness", "admission_complete")


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _text(fact):
    return " ".join(str(fact.get(key) or "") for key in ("claim", "injection"))


def _has_root(text, roots):
    return any(re.search(rf"\b{root}\w*\b", text, re.IGNORECASE) for root in roots)


def _direction(text, left, right):
    """Conservative direction check; relation mention and direction remain separate flags."""
    left, right = left.casefold(), right.casefold()
    for segment in re.split(r"[\n.!?]+", text.casefold()):
        lpos, rpos = segment.find(left), segment.find(right)
        if lpos < 0 or rpos < 0:
            continue
        if lpos < rpos:
            window = segment[lpos:rpos + len(right) + 100]
            if _has_root(window, CALL_ROOTS):
                return True
        else:
            window = segment[rpos:lpos + len(left) + 100]
            if _has_root(window, SUPPLY_ROOTS):
                return True
        if re.search(rf"{re.escape(right)}\b[^.\n]{{0,100}}\b(?:called|invoked|used)\s+by\b"
                     rf"[^.\n]{{0,100}}\b{re.escape(left)}\b", segment):
            return True
    return False


def score_candidate(fact, expectation, cited_keys, admitted_keys):
    """Score one CM candidate against ground truth and resolved path+symbol citation sets."""
    text = _text(fact)
    folded = text.casefold()
    left, right = expectation["relation"]
    both = left.casefold() in folded and right.casefold() in folded
    relation_mentioned = both and _has_root(folded, CALL_ROOTS + SUPPLY_ROOTS)
    direction = _direction(text, left, right)
    exact = expectation["value"].casefold() in folded
    terms = expectation.get("context_terms") or []
    context_symbol = expectation.get("context_symbol")
    context = (all(term.casefold() in folded for term in terms)
               and (not context_symbol or context_symbol.casefold() in folded)) if terms else None
    expected_keys = {f"{expectation['path']}::{symbol}" for symbol in expectation["relation"]}
    cited, admitted = set(cited_keys), set(admitted_keys)
    return {
        "id": fact.get("id"), "claim": fact.get("claim"), "injection": fact.get("injection"),
        "relation_mentioned": relation_mentioned, "direction_correct": direction,
        "exact_value": exact, "context_correct": context,
        "context_source": ("comment-only-not-code-proof" if expectation.get("comment_only")
                           else "code-observation"),
        "correct_answer": bool(direction and exact and context is not False),
        "expected_source_keys": sorted(expected_keys),
        "cited_source_keys": sorted(cited),
        "admitted_source_keys": sorted(admitted),
        "sources_complete": expected_keys <= cited,
        "admitted_complete": expected_keys <= admitted,
    }


def _candidate_keys(rows):
    out = {}
    for row in rows or []:
        for candidate in row.get("candidate_ids") or []:
            out.setdefault(candidate, set()).add(row.get("key"))
    return out


def _aggregate(candidates, expectation):
    terms = expectation.get("context_terms") or []
    return {
        "correct_relation": any(row["direction_correct"] for row in candidates),
        "exact_value": any(row["relation_mentioned"] and row["exact_value"]
                           for row in candidates),
        "context_correct": (any(row["context_correct"] is True for row in candidates)
                            if terms else None),
        "correct_answer": any(row["correct_answer"] for row in candidates),
        "source_completeness": any(row["sources_complete"] for row in candidates),
        "admission_complete": any(row["admitted_complete"] for row in candidates),
    }


def _empty_quality():
    return {field: None for field in QUALITY_FIELDS}


def score_tick(scenario, arm, record, call_meta=None):
    """Score one call record against its mapped tick; missing/failed calls stay unassessed."""
    if call_meta is None:
        index = record.get("call_index") if record else None
        call_meta = next((row for row in arm.get("calls", []) if row.get("call_index") == index),
                         arm["calls"][0] if len(arm.get("calls", [])) == 1 else {})
    fold, kind = call_meta.get("fold"), call_meta.get("kind") or (record or {}).get("kind")
    base = {"fold": fold, "kind": kind, "call_index": call_meta.get("call_index"),
            "raw_response_used": bool((record or {}).get("raw_response")),
            "native_candidates": 0, "cm_candidates": 0, "candidates": []}
    if record is None:
        return dict(base, assessment="missing-call-record", **_empty_quality())
    if record.get("status") != "answered":
        return dict(base, assessment=record.get("status") or "failed",
                    error=record.get("stderr_tail"), **_empty_quality())
    raw = record.get("raw_response") or ""
    try:
        payload = json.loads(raw)
        facts = payload["facts"]
        assert isinstance(facts, list)
    except (ValueError, TypeError, KeyError, AssertionError, json.JSONDecodeError):
        return dict(base, assessment="invalid-response", **_empty_quality())
    cm_facts = [fact for fact in facts if isinstance(fact, dict)
                and any(key in fact for key in ("source", "sources", "dependencies"))]
    native = [fact for fact in facts if isinstance(fact, dict) and fact not in cm_facts]
    base.update({"native_candidates": len(native), "cm_candidates": len(cm_facts)})
    if kind == "native":
        return dict(base, assessment="cm-not-asked-native-fallback", **_empty_quality())
    tick = next((row for row in (arm.get("public", {}).get("ticks") or [])
                 if row.get("fold") == fold), {})
    cited, admitted = _candidate_keys(tick.get("cited")), _candidate_keys(tick.get("admitted"))
    expectation = R.expectation(scenario, fold)
    candidates = [score_candidate(fact, expectation, cited.get(fact.get("id"), set()),
                                  admitted.get(fact.get("id"), set())) for fact in cm_facts]
    quality = _aggregate(candidates, expectation)
    return dict(base, assessment="scored-shared-response", candidates=candidates,
                no_cm_candidate=not candidates,
                citation_unresolved=tick.get("citation_unresolved") or [],
                rejected=tick.get("rejected") or [], **quality)


def score_stock(scenario, arm, fold):
    """Score the final admitted product stock independently of model-session context."""
    expectation = R.expectation(scenario, fold)
    candidates = []
    for fact in arm.get("stock", []):
        proofs = (fact.get("spec") or {}).get("proof") or []
        keys = {f"{proof.get('path')}::{proof.get('symbol')}" for proof in proofs}
        active = keys if fact.get("state") == "ACTIVE" else set()
        candidates.append(score_candidate(fact, expectation, keys, active))
    return dict(_aggregate(candidates, expectation), assessment="final-admitted-stock",
                candidates=candidates, stock_entries=len(arm.get("stock", [])))


def usage_summary(records):
    """Sum actual attempted-call usage; unknown fields remain null with explicit call ids."""
    attempted = [row for row in records if not str(row.get("status", "")).startswith("not-run")]
    result = {"attempted_calls": len(attempted),
              "call_status_counts": dict(Counter(row.get("status") for row in attempted)),
              "prompt_chars": sum(row.get("prompt_chars") or 0 for row in attempted)}
    missing_usage = set()
    for field in ("input_tokens", "output_tokens", "total_tokens", "cached_input_tokens"):
        values, missing = [], []
        for row in attempted:
            value = (row.get("usage") or {}).get(field)
            if _number(value):
                values.append(value)
            else:
                missing.append(row.get("call_index"))
        result[field] = sum(values) if values and not missing else None
        result[f"missing_{field}_calls"] = missing
        if field != "cached_input_tokens":
            missing_usage.update(missing)
    result["missing_usage_calls"] = sorted(missing_usage)
    costs, missing_cost = [], []
    for row in attempted:
        value = row.get("cost_usd")
        if _number(value):
            costs.append(value)
        else:
            missing_cost.append(row.get("call_index"))
    result["cost_usd"] = sum(costs) if costs and not missing_cost else None
    result["missing_cost_calls"] = missing_cost
    return result


def context_summary(records):
    """Audit exported session retention; this does not claim access to internal model memory."""
    attempted = [row for row in records if not str(row.get("status", "")).startswith("not-run")]
    sessions = [row for row in attempted if row.get("session_id")]
    ids = [row["session_id"] for row in sessions]
    missing = [row.get("call_index") for row in attempted
               if not row.get("session_id") or row.get("earlier_session_ids") is None
               or not isinstance(row.get("prior_context_present"), bool)]
    prior = [row.get("call_index") for row in attempted if row.get("prior_context_present")]
    resumed = [row.get("call_index") for row in attempted if row.get("resume_used")]
    independent = bool(ids) and len(set(ids)) == len(ids) and not resumed
    if prior or resumed:
        status = "prior-context-present"
    elif missing or not independent:
        status = "unknown"
    else:
        status = "no-prior-context-in-exports"
    conversation, conversation_missing = [], []
    for row in attempted:
        value = row.get("conversation_context_tokens")
        if _number(value):
            conversation.append(value)
        else:
            conversation_missing.append(row.get("call_index"))
    return {
        "status": status, "session_ids": ids, "unique_session_ids": sorted(set(ids)),
        "independent_sessions": independent, "prior_context_calls": prior,
        "resume_calls": resumed, "missing_context_calls": missing,
        "retention_audit_complete": not missing,
        "conversation_context_tokens": (sum(conversation)
                                         if conversation and not conversation_missing else None),
        "missing_conversation_context_calls": conversation_missing,
        "limit": "exported session metadata only; internal model memory is not observable",
    }


def _load_json(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def _load_calls(path):
    try:
        return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
                if line.strip()]
    except OSError:
        return []


def analyze_arm(scenario, policy, arm_dir):
    arm_dir = Path(arm_dir)
    arm = _load_json(arm_dir / "arm-result.json", {})
    records = _load_calls(arm_dir / "calls.jsonl")
    by_index = {row.get("call_index"): row for row in records}
    ticks = [score_tick(scenario, arm, by_index.get(meta.get("call_index")), meta)
             for meta in arm.get("calls", [])]
    complete = (len(ticks) == len(R.TICKS)
                and all(row.get("assessment") in {"scored-shared-response",
                                                  "cm-not-asked-native-fallback"} for row in ticks))
    return {"scenario": scenario, "policy": policy, "ticks": ticks, "complete": complete,
            "final_stock": score_stock(scenario, arm, R.TICKS[-1]) if arm else None,
            "usage": usage_summary(records), "context": context_summary(records),
            "stock_entries": len(arm.get("stock", []))}


def _tick(arm, fold):
    return next((row for row in arm.get("ticks", []) if row.get("fold") == fold), None)


def _retained_before(arm, fold, field):
    """Whether an earlier admitted answer is still present in the final product stock.

    This is an explicitly recorded inference from admission history plus the final stock, not a
    per-tick stock snapshot. No forget/retire operation exists in these experiment arms.
    """
    final = arm.get("final_stock") or {}
    if final.get(field) is not True:
        return False
    earlier = [row for row in arm.get("ticks", []) if (row.get("fold") or 0) < fold]
    if field in {"source_completeness", "admission_complete"}:
        return any(row.get("admission_complete") is True for row in earlier)
    return any(row.get("correct_answer") is True and row.get("admission_complete") is True
               for row in earlier)


def compare_scenario(name, witness, novelty):
    cycles, losses, redundant, regressions = [], [], [], []
    for fold in R.TICKS:
        left, right = _tick(witness, fold), _tick(novelty, fold)
        row = {"fold": fold, "witness": left, "novelty": right, "losses": [],
               "redundant_omissions": [], "response_regressions": [],
               "correctness_parity": None, "total_tokens_delta": None, "cost_usd_delta": None}
        if left and right:
            for field in ("correct_answer", "correct_relation", "exact_value", "context_correct",
                          "source_completeness", "admission_complete"):
                if left.get(field) is not True:
                    continue
                value = right.get(field)
                retained = _retained_before(novelty, fold, field)
                if right.get("kind") == "native" and value is None:
                    item = {"fold": fold, "component": field,
                            "mechanism": ("no-cm-call-retained-in-stock" if retained
                                          else "no-cm-call"),
                            "retention_inference": "earlier-admission-and-final-stock"}
                    target = redundant if retained else losses
                    row["redundant_omissions" if retained else "losses"].append(item)
                    target.append(item)
                elif value is False:
                    item = {"fold": fold, "component": field,
                            "mechanism": ("response-regression-retained-in-stock" if retained
                                          else "response-or-admission"),
                            "retention_inference": "earlier-admission-and-final-stock"}
                    target = regressions if retained else losses
                    row["response_regressions" if retained else "losses"].append(item)
                    target.append(item)
            if left.get("kind") == right.get("kind") == "shared" and \
                    isinstance(left.get("correct_answer"), bool) and \
                    isinstance(right.get("correct_answer"), bool):
                row["correctness_parity"] = left["correct_answer"] == right["correct_answer"]
        cycles.append(row)
    left_usage, right_usage = witness.get("usage", {}), novelty.get("usage", {})
    if _number(left_usage.get("total_tokens")) and _number(right_usage.get("total_tokens")):
        for row in cycles:
            row["total_tokens_delta"] = right_usage["total_tokens"] - left_usage["total_tokens"]
    if _number(left_usage.get("cost_usd")) and _number(right_usage.get("cost_usd")):
        for row in cycles:
            row["cost_usd_delta"] = right_usage["cost_usd"] - left_usage["cost_usd"]
    return {"scenario": name, "cycles": cycles, "losses": losses,
            "redundant_omissions": redundant, "response_regressions": regressions,
            "witness_baseline_correct": any((_tick(witness, fold) or {}).get("correct_answer") is True
                                             for fold in R.TICKS),
            "total_tokens_delta": right_usage.get("total_tokens") - left_usage.get("total_tokens")
                                    if _number(left_usage.get("total_tokens")) and
                                    _number(right_usage.get("total_tokens")) else None,
            "cost_usd_delta": right_usage.get("cost_usd") - left_usage.get("cost_usd")
                              if _number(left_usage.get("cost_usd")) and
                              _number(right_usage.get("cost_usd")) else None}


def decide(scenarios, arms):
    """Apply the frozen decision rule conservatively; never infer production adoption."""
    complete = all(arm.get("complete") for arm in arms)
    retention = all(arm.get("context", {}).get("retention_audit_complete") for arm in arms)
    losses = [loss for scene in scenarios for loss in scene["losses"]]
    answer_losses = {scene["scenario"] for scene in scenarios for loss in scene["losses"]
                     if loss["component"] == "correct_answer"}
    source_losses = {scene["scenario"] for scene in scenarios for loss in scene["losses"]
                     if loss["component"] in {"source_completeness", "admission_complete"}}
    parity = [cycle["correctness_parity"] for scene in scenarios for cycle in scene["cycles"]]
    economics = [(scene["total_tokens_delta"], scene["cost_usd_delta"]) for scene in scenarios]
    economics_known = all(_number(tokens) and _number(cost) for tokens, cost in economics)
    economics_not_greater = economics_known and all(tokens <= 0 and cost <= 0
                                                    for tokens, cost in economics)
    baseline = all(scene["witness_baseline_correct"] for scene in scenarios)
    gain = any(cycle["correctness_parity"] is False and
               (cycle["novelty"] or {}).get("correct_answer") is True and
               (cycle["witness"] or {}).get("correct_answer") is False
               for scene in scenarios for cycle in scene["cycles"])
    higher_without_gain = (economics_known and all(tokens > 0 for tokens, _cost in economics)
                           and not gain)
    reasons = []
    if not complete:
        reasons.append("missing-invalid-or-incomplete-calls")
    if not retention:
        reasons.append("retention-audit-incomplete")
    if losses:
        reasons.append("useful-information-loss")
    if not baseline:
        reasons.append("witness-baseline-not-established")
    if any(value is False for value in parity):
        reasons.append("shared-correctness-parity-failed")
    if not economics_known:
        reasons.append("economics-unknown")
    if len(answer_losses) >= 2 or len(source_losses) >= 2 or higher_without_gain:
        decision = "reject"
        reasons.append("reject-threshold-met")
    elif (complete and retention and not losses and baseline and economics_not_greater
          and all(value is not False for value in parity)):
        decision = "adopt_for_further_validation"
        reasons.append("all-pilot-gates-passed")
    else:
        decision = "defer"
        reasons.append("evidence-insufficient-or-mixed")
    if not complete or not retention:
        decision = "defer"  # missing evidence never becomes a rejection by omission
        reasons.append("missing-evidence-forces-defer")
    return {"recommended_decision": decision, "production_adoption": False,
            "reasons": sorted(set(reasons)),
            "correct_answer_loss_scenarios": sorted(answer_losses),
            "source_loss_scenarios": sorted(source_losses),
            "all_arms_complete": complete, "retention_audit_complete": retention,
            "economics_known": economics_known, "economics_not_greater": economics_not_greater}


def analyze_run(out):
    out = Path(out)
    arms = {(scenario, policy): analyze_arm(scenario, policy, out / "arms" / f"{scenario}-{policy}")
            for scenario in R.SCENARIOS for policy in R.ARMS}
    scenarios = [compare_scenario(name, arms[(name, "witness")], arms[(name, "novelty")])
                 for name in R.SCENARIOS]
    decision = decide(scenarios, list(arms.values()))
    return {"schema": "novelty-fold-real-analysis/v1", "protocol": R.protocol(),
            "arms": {f"{scenario}-{policy}": arm for (scenario, policy), arm in arms.items()},
            "scenarios": scenarios, "decision": decision,
            "limits": R.protocol()["limits"] + [
                "exported session metadata cannot prove what parameters or internal state a model retains",
                "automatic direction scoring is conservative; relation mention and direction are reported separately",
            ]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=EXPERIMENTS / "novelty-fold-real-model")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    try:
        out.relative_to(EXPERIMENTS.resolve())
    except ValueError as exc:
        raise SystemExit("output-must-stay-inside-experiments") from exc
    report = analyze_run(out)
    path = out / "analysis.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")
    print(json.dumps({"analysis": str(path), "decision": report["decision"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
