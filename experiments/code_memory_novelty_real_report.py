"""Audit provenance and render the real novelty/fold report; no model or network call."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
for _path in (str(EXPERIMENTS.parent), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import code_memory_novelty_real_analysis as A
import code_memory_novelty_real_scenarios as S

CALL_PREFIX = "Answer with text only; do not call any tool.\n\n"


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return default


def _calls(path):
    try:
        return [json.loads(line) for line in Path(path).read_text(encoding="utf-8").splitlines()
                if line.strip()]
    except OSError:
        return []


def _model_entry(config):
    alias = config.get("active_model")
    models = config.get("models")
    if isinstance(models, dict):
        return alias, models.get(alias) or {}
    if isinstance(models, list):
        return alias, next((row for row in models if alias in (row.get("alias"), row.get("name"))), {})
    return alias, {}


def audit_model_settings(out):
    """Read effective model settings only; never copy credentials or effective config wholesale."""
    rows = []
    for path in sorted(Path(out).glob("arms/*/real-calls/*/export.json")):
        export = _load(path, {}) or {}
        alias, entry = _model_entry(export.get("config") or {})
        rows.append({
            "arm": path.parents[2].name, "call": path.parent.name,
            "session_id": export.get("session_id"), "vibe_version": export.get("vibe_version"),
            "active_model": alias,
            "thinking": entry.get("thinking"), "temperature": entry.get("temperature"),
            "seed": entry.get("seed"), "input_price": entry.get("input_price"),
            "output_price": entry.get("output_price"),
            "limits": export.get("limits"), "usage": export.get("usage"),
            "cost_usd": export.get("cost_usd"), "outcome": export.get("outcome"),
        })
    keys = ("active_model", "thinking", "temperature", "seed", "input_price", "output_price",
            "vibe_version")
    mismatches = [key for key in keys if len({json.dumps(row.get(key), sort_keys=True)
                                               for row in rows}) > 1]
    unique = []
    seen = set()
    for row in rows:
        settings = {key: row.get(key) for key in keys}
        marker = json.dumps(settings, sort_keys=True)
        if marker not in seen:
            seen.add(marker)
            unique.append(settings)
    return {"call_count": len(rows), "calls": rows, "unique_settings": unique,
            "mismatches": mismatches}


def audit_provenance(out):
    """Cross-check arm maps, raw responses, prompt files, exports and session independence."""
    out = Path(out)
    errors, warnings = [], []
    response_hashes, session_ids = defaultdict(list), defaultdict(list)
    first_prompts = {}
    answered = total = 0
    for arm_dir in sorted((out / "arms").iterdir()):
        if not arm_dir.is_dir():
            continue
        document = _load(arm_dir / "arm-result.json", {}) or {}
        records = _calls(arm_dir / "calls.jsonl")
        by_index = {row.get("call_index"): row for row in records}
        total += len(records)
        for meta in document.get("calls", []):
            index = meta.get("call_index")
            record = by_index.get(index)
            if record is None:
                errors.append(f"missing-call-record:{arm_dir.name}:{index}")
                continue
            if record.get("prompt_sha256") != meta.get("prompt_sha256"):
                errors.append(f"prompt-hash-mismatch:{arm_dir.name}:{index}")
            if record.get("kind") != meta.get("kind"):
                errors.append(f"call-kind-mismatch:{arm_dir.name}:{index}")
            if meta.get("fold") is None:
                errors.append(f"unmapped-tick:{arm_dir.name}:{index}")
        for record in records:
            index = record.get("call_index")
            status = record.get("status")
            if status == "answered":
                answered += 1
                raw = record.get("raw_response")
                if not raw:
                    errors.append(f"missing-raw-response:{arm_dir.name}:{index}")
                elif _sha(raw) != record.get("response_sha256"):
                    errors.append(f"response-hash-mismatch:{arm_dir.name}:{index}")
                else:
                    response_hashes[record.get("response_sha256")].append(f"{arm_dir.name}:{index}")
                export_dir = Path(record.get("export_dir") or "")
                export = _load(export_dir / "export.json") if str(export_dir) else None
                if not export:
                    errors.append(f"missing-export:{arm_dir.name}:{index}")
                elif export.get("session_id") != record.get("session_id"):
                    errors.append(f"session-id-mismatch:{arm_dir.name}:{index}")
                prompt_file = Path(record.get("prompt_file") or "")
                try:
                    sent = prompt_file.read_text(encoding="utf-8")
                    if _sha(sent) != record.get("sent_prompt_sha256"):
                        errors.append(f"sent-prompt-hash-mismatch:{arm_dir.name}:{index}")
                except OSError:
                    errors.append(f"missing-prompt-file:{arm_dir.name}:{index}")
            if record.get("session_id"):
                session_ids[record["session_id"]].append(f"{arm_dir.name}:{index}")
        ordered = sorted(records, key=lambda row: row.get("call_index") if
                         isinstance(row.get("call_index"), int) else -1)
        if ordered:
            scenario, policy = arm_dir.name.rsplit("-", 1)
            first_prompts.setdefault(scenario, {})[policy] = ordered[0].get("prompt_sha256")
    parity = {}
    for scenario, arms in sorted(first_prompts.items()):
        if set(arms) == set(S.ARMS):
            parity[scenario] = arms["witness"] == arms["novelty"]
            if not parity[scenario]:
                errors.append(f"initial-prompt-mismatch:{scenario}")
        else:
            parity[scenario] = None
    duplicates = [{"response_sha256": digest, "calls": calls}
                  for digest, calls in sorted(response_hashes.items()) if len(calls) > 1]
    if duplicates:
        warnings.append("duplicate-response-hashes")
    duplicate_sessions = {sid: calls for sid, calls in session_ids.items() if len(calls) > 1}
    for sid in duplicate_sessions:
        errors.append(f"duplicate-session-id:{sid}")
    return {"call_records": total, "answered_calls": answered, "errors": sorted(set(errors)),
            "warnings": warnings, "initial_prompt_parity": parity,
            "duplicate_response_hashes": duplicates, "duplicate_session_ids": duplicate_sessions,
            "distinct_response_hashes": len(response_hashes),
            "distinct_session_ids": len(session_ids)}


def guard_decision(analysis, provenance, model_audit=None):
    """Integrity or pairing failure can only make the recommendation more conservative."""
    decision = copy.deepcopy(analysis["decision"])
    reasons = set(decision.get("reasons") or [])
    if provenance.get("errors"):
        decision["recommended_decision"] = "defer"
        decision["production_adoption"] = False
        reasons.add("provenance-audit-failed")
    if model_audit and model_audit.get("mismatches"):
        decision["recommended_decision"] = "defer"
        decision["production_adoption"] = False
        reasons.add("model-settings-mismatch")
    decision["reasons"] = sorted(reasons)
    return decision


def _sum_arms(analysis, field):
    values = [arm["usage"].get(field) for arm in analysis["arms"].values()]
    return sum(values) if values and all(A._number(value) for value in values) else None


def build_evidence_summary(out, analysis):
    out = Path(out)
    provenance = audit_provenance(out)
    model = audit_model_settings(out)
    guarded = copy.deepcopy(analysis)
    guarded["decision"] = guard_decision(analysis, provenance, model)
    scenarios = []
    for scene in guarded["scenarios"]:
        name = scene["scenario"]
        witness = guarded["arms"][f"{name}-witness"]
        novelty = guarded["arms"][f"{name}-novelty"]
        scenarios.append({
            "scenario": name, "total_tokens_delta": scene["total_tokens_delta"],
            "cost_usd_delta": scene["cost_usd_delta"], "losses": scene["losses"],
            "redundant_omissions": scene["redundant_omissions"],
            "response_regressions": scene["response_regressions"],
            "witness_usage": witness["usage"], "novelty_usage": novelty["usage"],
            "witness_context": witness["context"], "novelty_context": novelty["context"],
            "witness_final_stock": witness["final_stock"],
            "novelty_final_stock": novelty["final_stock"],
        })
    protocol_paths = {}
    for name in ("protocol-precall.json", "protocol-analysis-clarification.json"):
        path = out / name
        protocol_paths[name] = hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
    totals = {field: _sum_arms(guarded, field) for field in
              ("prompt_chars", "input_tokens", "output_tokens", "total_tokens", "cost_usd")}
    for policy in S.ARMS:
        arms = [arm for key, arm in guarded["arms"].items() if key.endswith("-" + policy)]
        totals[policy] = {field: (sum(arm["usage"].get(field) for arm in arms)
                                  if all(A._number(arm["usage"].get(field)) for arm in arms) else None)
                          for field in ("prompt_chars", "input_tokens", "output_tokens",
                                        "total_tokens", "cost_usd")}
    return {"schema": "novelty-fold-evidence-summary/v1", "decision": guarded["decision"],
            "protocol_sha256": protocol_paths, "provenance": provenance, "model": model,
            "scenarios": scenarios, "totals": totals}


def _bool(value):
    return "n/a" if value is None else ("oui" if value else "non")


def _number(value):
    return "inconnu" if value is None else f"{value:,}".replace(",", " ")


def _stock_row(stock):
    stock = stock or {}
    return (f"réponse={_bool(stock.get('correct_answer'))}, sources={_bool(stock.get('source_completeness'))}, "
            f"admission={_bool(stock.get('admission_complete'))}, entrées={stock.get('stock_entries')}")


def render_markdown(analysis, summary):
    decision = summary["decision"]
    provenance, model = summary["provenance"], summary["model"]
    lines = [
        "# Comparaison réelle du filtre novelty/fold", "",
        f"**Décision recommandée : `{decision['recommended_decision']}` — adoption production : non.**", "",
        "## Périmètre et intégrité", "",
        "Comparaison principale : **témoin sans filtre novelty/fold** contre **variante avec filtre**, "
        "sur les mêmes sessions, questions et ticks 2/5/8. Aucun classement ranked/unranked n’est étudié ici.", "",
        f"- Appels réels : {provenance['answered_calls']}/{provenance['call_records']} répondus ; "
        f"{provenance['distinct_response_hashes']} hashes de réponse distincts ; "
        f"{provenance['distinct_session_ids']} Sessions distinctes.",
        f"- Erreurs de provenance : {len(provenance['errors'])} ; avertissements : "
        f"{', '.join(provenance['warnings']) or 'aucun'}.",
        f"- Parité du premier prompt : `{json.dumps(provenance['initial_prompt_parity'], sort_keys=True)}`.",
        f"- Paramètres modèle effectifs : `{json.dumps(model['unique_settings'], sort_keys=True)}` ; "
        f"divergences : `{model['mismatches']}`.",
        f"- Hash protocole pré-appel : `{summary['protocol_sha256']['protocol-precall.json']}`.",
        f"- Hash clarification d’analyse : `{summary['protocol_sha256']['protocol-analysis-clarification.json']}` "
        "(classification perte/redondance/régression seulement ; fixtures, appels et seuils inchangés).", "",
        "## Résultat apparié par scénario", "",
        "| Scénario | Tokens témoin | Tokens novelty | Δ novelty − témoin | Δ coût USD | Pertes utiles | Omissions redondantes | Régressions |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for scene in summary["scenarios"]:
        lines.append(
            f"| `{scene['scenario']}` | {_number(scene['witness_usage']['total_tokens'])} | "
            f"{_number(scene['novelty_usage']['total_tokens'])} | {_number(scene['total_tokens_delta'])} | "
            f"{_number(scene['cost_usd_delta'])} | {len(scene['losses'])} | "
            f"{len(scene['redundant_omissions'])} | {len(scene['response_regressions'])} |")
    totals = summary["totals"]
    lines += ["", "## Effet cumulé : le prompt seul ne suffit pas", "",
              "| Bras | Caractères de prompt | Tokens d’entrée | Tokens de sortie | Tokens totaux | Coût USD |",
              "|---|---:|---:|---:|---:|---:|"]
    for policy in S.ARMS:
        row = totals[policy]
        lines.append(f"| {policy} | {_number(row['prompt_chars'])} | {_number(row['input_tokens'])} | "
                     f"{_number(row['output_tokens'])} | {_number(row['total_tokens'])} | "
                     f"{_number(row['cost_usd'])} |")
    lines += ["", "Les tokens fournisseur incluent le système, les outils et la réponse. Les tokens de sortie "
              "peuvent donc annuler une réduction de prompt. Un coût `0.0` est une valeur rapportée par "
              "l’export, pas une généralisation à un autre compte ou fournisseur.", "",
              "## Qualité par tick", "",
              "| Scénario | Tick | Bras | Appel | Relation | Valeur | Contexte | Réponse | Sources | Admission | Refus / citations non résolues |",
              "|---|---:|---|---|---|---|---|---|---|---|---|"]
    for key, arm in sorted(analysis["arms"].items()):
        for tick in arm["ticks"]:
            unresolved = [row.get("reason") for row in tick.get("citation_unresolved") or []]
            rejected = [reason for row in tick.get("rejected") or []
                        for reason in row.get("reasons") or []]
            reasons = sorted(set(unresolved + rejected)) or ["—"]
            lines.append(
                f"| `{arm['scenario']}` | {tick['fold']} | {arm['policy']} | {tick['kind']} | "
                f"{_bool(tick.get('correct_relation'))} | {_bool(tick.get('exact_value'))} | "
                f"{_bool(tick.get('context_correct'))} | {_bool(tick.get('correct_answer'))} | "
                f"{_bool(tick.get('source_completeness'))} | {_bool(tick.get('admission_complete'))} | "
                f"{', '.join(reasons)} |")
    lines += ["", "`non demandé` (valeurs n/a) sur un appel native signifie que CM n’a pas été présenté ; "
              "ce n’est pas noté comme une mauvaise réponse du modèle.", "",
              "## Stock admissionné final et contexte conservé", "",
              "| Scénario | Stock témoin | Stock novelty | Sessions / contexte |",
              "|---|---|---|---|"]
    for scene in summary["scenarios"]:
        name = scene["scenario"]
        witness = analysis["arms"][f"{name}-witness"]
        novelty = analysis["arms"][f"{name}-novelty"]
        context = (f"témoin : {witness['context']['status']}, {len(witness['context']['session_ids'])} Sessions ; "
                   f"novelty : {novelty['context']['status']}, {len(novelty['context']['session_ids'])} Sessions")
        lines.append(f"| `{name}` | {_stock_row(scene['witness_final_stock'])} | "
                     f"{_stock_row(scene['novelty_final_stock'])} | {context} |")
    lines += ["", "La rétention produit est inférée d’une admission antérieure encore présente dans le stock "
              "final, car ces bras ne font ni forget ni retire. Ce n’est pas un snapshot du stock à chaque tick. "
              "Les exports montrent des Sessions indépendantes sans `--resume` ; ils ne permettent pas d’affirmer "
              "quoi que ce soit sur une mémoire interne non observable du modèle.", "",
              "## Décision et suite recommandée", "",
              f"**{decision['recommended_decision']}** — raisons : `{', '.join(decision['reasons'])}`.", "",
              "Ne pas adopter le filtre en l’état. Conserver novelty comme prototype : `pure_reread` montre une "
              "économie cumulée avec stock conservé, mais les deux autres scénarios coûtent plus de tokens totaux "
              "et la qualité est mixte. Répliquer les paires avec plusieurs draws, pré-enregistrer le traitement "
              "de la verbosité de sortie et exiger à la fois parité de qualité et économie cumulée avant toute "
              "nouvelle décision. Le gain de stock observé dans `qualified_collision` est une piste, pas une "
              "attribution causale : le témoin y produit des citations/admissions différentes.", "",
              "## Limites", ""]
    lines += [
        "- Une seule réponse réelle par bras et tick, à température 1.0 sans seed exposé : la variabilité stochastique n’est pas séparée du filtre.",
        "- Les bras indépendants divergent après leurs premières réponses ; les effets tardifs sont cumulés, pas une estimation à variable unique contrôlée.",
        "- Le fallback shared → native change aussi la composition du prompt et la verbosité de sortie.",
        "- Les fixtures et vérités terrain sont synthétiques ; l’information de commentaire n’est pas une preuve de code.",
        "- Le scoring automatique de direction est conservateur et ne remplace pas une revue humaine des formulations ambiguës.",
        "", "## Preuves", "",
        "- `protocol-precall.json`, `protocol-analysis-clarification.json`, `offline-validation.json`",
        "- `run-manifest.json`, `arms/*/arm-result.json`, `arms/*/calls.jsonl`",
        "- `arms/*/prompts/*`, `arms/*/real-calls/*/export.json` et journals de Session",
        "- `analysis.json`, `evidence-summary.json`, `report.md`", "",
        "Aucun commit ni publication n’a été effectué.", "",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=EXPERIMENTS / "novelty-fold-real-model")
    args = parser.parse_args(argv)
    out = args.out.resolve()
    try:
        out.relative_to(EXPERIMENTS.resolve())
    except ValueError as exc:
        raise SystemExit("output-must-stay-inside-experiments") from exc
    analysis = A.analyze_run(out)
    summary = build_evidence_summary(out, analysis)
    analysis["decision"] = summary["decision"]
    (out / "analysis.json").write_text(json.dumps(analysis, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                                       encoding="utf-8")
    (out / "evidence-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    (out / "report.md").write_text(render_markdown(analysis, summary), encoding="utf-8")
    print(json.dumps({"report": str(out / "report.md"), "decision": summary["decision"],
                      "provenance_errors": summary["provenance"]["errors"],
                      "model_mismatches": summary["model"]["mismatches"]}, indent=2))
    return 2 if summary["provenance"]["errors"] or summary["model"]["mismatches"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
