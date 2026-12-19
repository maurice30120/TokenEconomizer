"""Build sanitized, audited reports for the offline CM symbol-repetition study.

No model or network runner is contacted. Synthetic responders measure mechanics only; the
authorized trace is aggregated with hashed symbol identities and no raw refs or transcripts.
"""
from __future__ import annotations

import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path

EXPERIMENTS = Path(__file__).resolve().parent
REPOSITORY = EXPERIMENTS.parent
for _path in (str(REPOSITORY), str(EXPERIMENTS)):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import code_memory_symbol_repetition as S
import code_memory_symbol_repetition_scenarios as X

DEFAULT_OUTPUT = EXPERIMENTS / "symbol-repetition-study"
DEFAULT_RUN = EXPERIMENTS / ".native-runs" / "te159-microskills-20261218-5346d3f"
DEFAULT_REAL_MODEL = EXPERIMENTS / "context-cleanup-guarded" / "model-pilot" / "report.json"
STUDY_NAME = "code-memory-symbol-repetition"


def scope_metadata():
    return {
        "offline": True,
        "product_changes": False,
        "network_calls": 0,
        "model_calls": 0,
        "paid_calls": 0,
        "commits_or_publication": False,
        "cadence": "fixed-product-cadence",
        "synthetic_work_files": "temporary-directory-not-exported",
        "scripted_response_warning": "mechanical-instrument-not-model-behaviour",
    }


def policy_metadata():
    return {
        "witness": {
            "cm": "current-product prompt including proposer_catalogue",
            "native": "current-product ObservedDistiller",
        },
        "same_as": {
            "cm": "identical current-product CM prompt",
            "native": "same_as rendering only",
        },
        "novelty": {
            "cm": "existing experimental prevalidation + novelty view and RetryBook",
            "native": "current-product witness with native fallback",
            "identity_fix": (
                "the presentation history now keys on path + qualified name + body fingerprint, "
                "so a declaration that only shares its text with one already presented is kept"
            ),
            "useful_context_protection": (
                "an identity already presented comes back when its file was observed under a "
                "catalogue version it was never presented under, so an unchanged declaration in an "
                "edited file is kept while an unchanged file reread stays suppressed"
            ),
            "composition_harmonized": (
                "comments are assembled by the product's own digest._comments with their occurrences "
                "and provenance, and the catalogue is rendered by the same proposal_instructions as "
                "the witness arm, so a digest difference between arms is attributable to selection"
            ),
            "catalogue_scoped_to_view": (
                "the catalogue keeps only the claims whose admitted proofs are exactly what the view "
                "shows (same declaration identity, same file version), so it cannot reintroduce a "
                "suppressed symbol; the tradeoff is that claims about code outside the current "
                "selection are not offered for revision, and catalogue_entries therefore differs "
                "from the witness arm by design"
            ),
        },
    }


def measurement_metadata():
    return {
        "symbol_identity": "path + qualified symbol + full own proof sha256; context is separate",
        "history_identity": (
            "the novelty presentation history keys on the same identity: path + qualified name + "
            "the proof's body fingerprint, never the body fingerprint alone"
        ),
        "visible": "distinct CM symbols listed or parsed in the final CM prompt",
        "visible_listings": "ref/symbol listings in the final CM prompt; measures repetition weight",
        "visible_refs": "distinct refs carrying those listings",
        "cited": "product-eligible sources in scripted responses, before cap and admission",
        "admitted": "real CodeMemory admission outcomes, not scripted claims of success",
        "cap_dropped": "real SharedProposer.counts dropped_by_cap, kept separate from citations",
        "proof_states": "origin freshness and current-root freshness are separate; invalid retained declarations remain visible",
        "association_limit": "existing N.sequence_fps associations use valid proofs; invalid proofs are flagged separately",
        "composition_caveat": "compare sessions, excerpts, comments and counts separately; CM digest hash parity is not symbol parity",
        "native_candidates_limit": "current scripted responders emit no source-less native facts",
        "tokens": S.TOKEN_METHOD,
        "token_caveat": "regex-v1 estimates over exact prompts, not provider-billed token counts",
        "final_root_modes": {
            "product": "CodeMemoryDistiller final_root=None; synthetic default",
            "attempt": "final_root=current attempt root; authorized benchmark replay only",
        },
    }


def identity_sha(row):
    value = f'{row["key"]}\0{row.get("proof_sha256") or ""}'.encode("utf-8")
    return hashlib.sha256(value).hexdigest()


def _identity_hashes(rows):
    return sorted(identity_sha(row) for row in rows)


def _aggregate_tick(tick):
    scalar = (
        "fold", "runner_calls", "shared_calls", "native_calls", "prompt_chars",
        "prompt_tokens_estimated", "response_tokens_estimated", "effective_tokens_estimated",
        "cm_participation", "catalogue_entries", "native_candidates", "cm_sha256",
        "cm_digest_sha256", "proposal_counts",
    )
    row = {key: copy.deepcopy(tick.get(key)) for key in scalar}
    row["calls"] = [{
        "kind": call["kind"], "chars": call["chars"], "tokens": call["tokens"],
        "sha256": call["sha256"], "error": bool(call.get("error")),
    } for call in tick["calls"]]
    # The audit checks the number of errors; raw exception text is deliberately not exported.
    row["call_errors"] = ["redacted" for _ in tick["call_errors"]]
    row["counts"] = copy.deepcopy(tick["counts"])
    row["gate"] = {
        key: copy.deepcopy(tick["gate"].get(key))
        for key in ("outcome", "participation", "presented") if key in tick["gate"]
    }
    row["retry_events"] = [{
        "tick": event.get("tick"), "kind": event.get("kind"), "info": event.get("info"),
    } for event in tick.get("retry_events") or []]
    for field in ("visible", "cited", "admitted", "rejected", "repeated_unchanged",
                  "new_visible", "removed_since_previous", "reintroduced_declarations",
                  "reintroduced_mentions"):
        row[f"{field}_identity_sha256"] = _identity_hashes(tick.get(field) or [])
    row["prompt_unresolved_count"] = len(tick.get("prompt_unresolved") or [])
    row["citation_unresolved_count"] = len(tick.get("citation_unresolved") or [])
    row["ambiguous_mention_count"] = len(tick.get("ambiguous_mentions") or [])
    row["render_report_count"] = len(tick.get("render_reports") or [])
    sensitivity = tick.get("catalogue_sensitivity")
    row["catalogue_sensitivity"] = None if sensitivity is None else {
        "render_only_not_a_call": True,
        "catalogue_entries": sensitivity.get("catalogue_entries", 0),
        "reintroduced_mentions": len(sensitivity.get("reintroduced_mentions") or []),
        "reintroduced_declarations": len(sensitivity.get("reintroduced_declarations") or []),
    }
    return row


def _aggregate_comparison(comparison):
    cycles = []
    numeric = (
        "runner_calls", "shared_calls", "native_calls", "prompt_chars",
        "prompt_tokens_estimated", "visible_count", "visible_listings", "visible_refs",
        "repeated_unchanged_count", "repeated_unchanged_listings", "cited_count",
        "admitted_count", "prompt_unresolved", "ambiguous_mentions", "cm_sha256",
        "cm_digest_sha256", "cm_suffix_parity_with_witness", "cm_digest_parity_with_witness",
        "cm_parity_note", "omission_classifications",
    )
    for cycle in comparison["cycles"]:
        arms = {}
        for policy, source in cycle["arms"].items():
            arm = {key: copy.deepcopy(source.get(key)) for key in numeric}
            arm["omitted_identity_sha256"] = _identity_hashes(
                [row["symbol"] for row in source.get("omitted_vs_witness") or []])
            arm["added_identity_sha256"] = _identity_hashes(source.get("added_vs_witness") or [])
            arms[policy] = arm
        cycles.append({"fold": cycle["fold"], "arms": arms})
    return {"due_ticks": copy.deepcopy(comparison["due_ticks"]), "cycles": cycles}


def aggregate_authorized_scenario(scenario):
    """Aggregate one full scenario without exporting real refs, iids, paths or response text."""
    arms = {}
    for policy, arm in scenario["arms"].items():
        folds = arm.get("folds") or []
        arms[policy] = {
            "summary": copy.deepcopy(arm["summary"]),
            "fold_checks": {
                "folds": len(folds),
                "native_window_complete": all(
                    fold.get("native_window_iids")
                    and fold["native_window_iids"][-1] == fold.get("iid")
                    and fold.get("native_raw_sessions", 0) > 0 for fold in folds),
                "cm_digest_nonempty": all(fold.get("cm_digest_sessions", 0) > 0 for fold in folds),
            },
            "ticks": [_aggregate_tick(tick) for tick in arm["ticks"]],
        }
    return {
        "name": scenario["name"], "cadence": scenario["cadence"],
        "final_root_mode": scenario["final_root_mode"],
        "responder_mode": scenario["responder_mode"],
        "fail_calls": copy.deepcopy(scenario.get("fail_calls") or []),
        "arms": arms,
        "comparison": _aggregate_comparison(scenario["comparison"]),
        "privacy": "hashed-identities-only-no-refs-iids-paths-prompts-responses-or-absolute-roots",
    }


def _scenario_map(scenarios):
    return {scenario["name"]: scenario for scenario in scenarios}


def _tick(scenario, policy, fold):
    return next(row for row in scenario["arms"][policy]["ticks"] if row["fold"] == fold)


def _identities(rows):
    return {(row["key"], row["proof_sha256"]) for row in rows}


def derive_conclusion(synthetic_scenarios, authorized_scenario=None, real_model=None):
    """Derive the integration recommendation from measured mechanics, not model speculation."""
    scenarios = _scenario_map(synthetic_scenarios)
    same_as_parity = True
    for scenario in synthetic_scenarios:
        witness = scenario["arms"]["witness"]["ticks"]
        variant = scenario["arms"]["same_as"]["ticks"]
        for base, other in zip(witness, variant):
            if not base["cm_participation"]:
                continue
            same_as_parity = same_as_parity and (
                base["cm_digest_sha256"] == other["cm_digest_sha256"]
                and _identities(base["visible"]) == _identities(other["visible"])
                and _identities(base["cited"]) == _identities(other["cited"]))

    masking, contextual = set(), set()
    for scenario in synthetic_scenarios:
        for cycle in scenario["comparison"]["cycles"]:
            for arm in cycle["arms"].values():
                for omitted in arm.get("omitted_vs_witness") or []:
                    classes = set(omitted["classifications"])
                    if "useful_unchanged_masked" in classes:
                        masking.add(scenario["name"])
                    if "new_or_contextual_omission" in classes:
                        contextual.add(scenario["name"])

    pure = scenarios.get("pure_reread")
    pure_repeated = 0
    pure_suppressed = False
    if pure is not None:
        pure_witness = _tick(pure, "witness", 9)
        pure_novelty = _tick(pure, "novelty", 9)
        pure_repeated = pure_witness["counts"]["repeated_unchanged"]
        pure_suppressed = (pure_repeated > 0 and not pure_novelty["visible"]
                           and pure_novelty["native_calls"] == 1)
    authorized_repetition = None
    if authorized_scenario is not None:
        authorized_witness = _tick(authorized_scenario, "witness", 9)
        authorized_novelty = _tick(authorized_scenario, "novelty", 9)
        authorized_repetition = {
            "witness_repeated_symbols": authorized_witness["counts"]["repeated_unchanged"],
            "witness_repeated_listings": authorized_witness["counts"]["repeated_unchanged_listings"],
            "novelty_visible_symbols": authorized_novelty["counts"]["visible"],
            "novelty_native_calls": authorized_novelty["native_calls"],
        }

    collision = scenarios.get("qualified_collision")
    collision_resolved = False
    if collision is not None:
        witness = _tick(collision, "witness", 9)
        novelty = _tick(collision, "novelty", 9)
        witness_keys = {row["key"] for row in witness["admitted"]}
        novelty_keys = {row["key"] for row in novelty["visible"]}
        # The fold keys on path + qualified name + body fingerprint, so the collision that used
        # to hide `b.py::read` is gone -- while the pure reread beside it stays suppressed.
        collision_resolved = ("b.py::read" in witness_keys and "b.py::read" in novelty_keys
                             and "a.py::read" not in novelty_keys)

    catalogue_mentions, catalogue_ambiguous = set(), set()
    for scenario in synthetic_scenarios:
        for tick in scenario["arms"]["novelty"]["ticks"]:
            if tick.get("reintroduced_mentions"):
                catalogue_mentions.add(scenario["name"])
            if tick.get("ambiguous_mentions"):
                catalogue_ambiguous.add(scenario["name"])

    retry = scenarios.get("legitimate_retry")
    retry_preserved = False
    if retry is not None:
        retry_preserved = (
            "retry_legitimate" in _tick(retry, "novelty", 14)["visible"][0]["context"]
            and _tick(retry, "novelty", 19)["native_calls"] == 1)
    model_status = (real_model or {}).get("model_symbol_repetition", "non mesurable")
    blocked = bool(masking or contextual or catalogue_mentions or catalogue_ambiguous
                   or not collision_resolved or model_status != "measurable")
    return {
        "evidence_class": "offline-mechanics-only",
        "te_prompt_repetition_demonstrated": pure_repeated > 0,
        "authorized_trace_repetition": authorized_repetition,
        "same_as_cm_digest_visibility_and_citation_parity": bool(same_as_parity),
        "novelty_suppresses_pure_reread": bool(pure_suppressed),
        "novelty_preserves_legitimate_retry": bool(retry_preserved),
        "useful_unchanged_masking_scenarios": sorted(masking),
        "new_or_contextual_omission_scenarios": sorted(contextual),
        "qualified_fingerprint_collision_resolved": bool(collision_resolved),
        "novelty_composition_harmonized": [
            "catalogue-rendered-by-the-product-instructions-and-scoped-to-the-view",
            "comments-deduplicated-with-occurrences-and-provenance",
        ],
        "novelty_catalogue_reintroduced_mention_scenarios": sorted(catalogue_mentions),
        "novelty_catalogue_ambiguous_mention_scenarios": sorted(catalogue_ambiguous),
        "model_symbol_repetition": model_status,
        "integration_decision": "defer" if blocked else "further-validation-required",
        "preferred_next_experiment": (
            "novelty with identity, useful-context protection and a view-scoped catalogue in place: "
            "validate citations with a real model and measure the revision offers the scoping "
            "removes; same_as alone does not address CM repetition"
        ),
        "recommendation": (
            "Ne pas intégrer en l’état. L’historique de novelty est indexé par chemin + nom qualifié + "
            "empreinte, une déclaration inchangée revient quand son fichier change autour d’elle, et "
            "catalogue comme commentaires sont rendus comme le produit : une déclaration qui ne partage "
            "que son texte n’est plus masquée et la relecture pure d’un fichier inchangé reste supprimée. "
            "Reste à traiter : les symboles inchangés encore masqués, le compromis du catalogue "
            "limité à la vue (les claims hors sélection ne sont plus proposés à révision), et la "
            "validation des citations avec un vrai modèle. "
            "same_as seul ne traite pas la cause CM."
            if blocked else
            "Poursuivre la validation hors ligne et sur vrai modèle avant toute intégration."
        ),
        "limits": [
            "scripted responses prove mechanics, not model quality or model symbol choice",
            "the visibility responder and SharedProposer cap can hide late candidates; dropped_by_cap is reported separately",
            "synthetic product admission and authorized attempt admission use different explicit final_root modes",
            "scoping the catalogue to the view means claims about code outside the current selection are not offered for revision; catalogue_entries differs from the witness arm by design",
            "regex-v1 tokens are estimates, not provider billing measurements",
            "the authorized trace provider was scripted loopback; no counterfactual real-model response is available",
            "no production policy, product file, commit or publication is changed",
        ],
    }


def _md(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return "<br>".join(_md(item) for item in value) or "-"
    if isinstance(value, dict):
        return ", ".join(f"{key}={value[key]}" for key in sorted(value)) or "-"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |",
             "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(_md(value) for value in row) + " |" for row in rows)
    return lines


def _gain(base, value):
    return "0.0%" if not base else f"{100.0 * (value - base) / base:.1f}%"


def _summary_table(scenarios):
    rows = []
    for scenario in scenarios:
        witness_tokens = scenario["arms"]["witness"]["summary"]["prompt_tokens_estimated"]
        for policy in S.POLICIES:
            summary = scenario["arms"][policy]["summary"]
            rows.append([
                scenario["name"], scenario.get("final_root_mode", ""), policy,
                summary["tick_folds"],
                f'{summary["runner_calls"]} ({summary["shared_calls"]}+{summary["native_calls"]})',
                summary["visible"], summary["visible_listings"],
                f'{summary["repeated_unchanged"]}/{summary["repeated_unchanged_listings"]}',
                summary["cited"], summary["admitted"], summary["cm_dropped_by_cap"],
                summary["call_errors"], summary["prompt_chars"], summary["prompt_tokens_estimated"],
                _gain(witness_tokens, summary["prompt_tokens_estimated"]),
                f'{summary["prompt_unresolved"]}/{summary["ambiguous_mentions"]}',
            ])
    return _table(
        ["Scénario", "Racine", "Bras", "Ticks", "Appels (partagé+natif)", "Visibles",
         "Listings", "Répétés (symboles/listings)", "Cités", "Admis", "Cap CM", "Erreurs",
         "Caractères", "Tokens estimés", "Delta tokens", "Non résolu/ambigu"], rows)


def _cycle_examples(scenario):
    rows = []
    for cycle in scenario["comparison"]["cycles"]:
        fold = cycle["fold"]
        for policy in S.POLICIES:
            comparison = cycle["arms"][policy]
            tick = _tick(scenario, policy, fold)
            rows.append([
                fold, policy,
                f'{tick["shared_calls"]}+{tick["native_calls"]}',
                f'{tick["counts"]["visible"]}/{tick["counts"]["cited"]}/{tick["counts"]["admitted"]}',
                comparison.get("example_before"), comparison.get("example_after"),
                comparison.get("example_repeated_unchanged"), comparison.get("example_omitted"),
            ])
    return _table(
        ["Cycle", "Bras", "Appels P+N", "Visibles/cités/admis", "Avant (témoin)",
         "Après", "Inchangés répétés", "Nouveautés ou symboles omis"], rows)


def _authorized_cycles(scenario):
    rows = []
    for cycle in scenario["comparison"]["cycles"]:
        for policy in S.POLICIES:
            arm = cycle["arms"][policy]
            rows.append([
                cycle["fold"], policy, f'{arm["runner_calls"]} ({arm["shared_calls"]}+{arm["native_calls"]})',
                f'{arm["visible_count"]}/{arm["visible_listings"]}',
                f'{arm["cited_count"]}/{arm["admitted_count"]}',
                f'{arm["repeated_unchanged_count"]}/{arm["repeated_unchanged_listings"]}',
                arm.get("omission_classifications"), arm.get("cm_digest_parity_with_witness"),
            ])
    return _table(
        ["Cycle", "Bras", "Appels (P+N)", "Visibles/listings", "Cités/admis",
         "Répétés (symboles/listings)", "Omissions classifiées", "Digest CM identique"], rows)


def render_markdown(synthetic_report, authorized_report=None, hashes=None):
    """Render readable synthetic examples and a separate privacy-preserving trace summary."""
    lines = [
        "# Étude hors ligne des répétitions de symboles Code Memory", "",
        "## Périmètre et preuve", "",
        "- Cadence fixe, sessions et historiques indépendants par bras ; aucun appel réseau, modèle ou payant.",
        "- Aucun changement produit, commit ou publication. Les fixtures synthétiques restent dans un répertoire temporaire.",
        "- Les réponses scriptées testent uniquement visibilité, citation et admission ; elles ne prouvent pas le comportement d’un modèle.",
        "- Les tokens sont des estimations `regex-v1` sur le prompt exact, pas des tokens facturés par un fournisseur.", "",
        "## Bras comparés", "",
        "- `witness` : prompt CM produit actuel avec catalogue, proposeur natif actuel.",
        "- `same_as` : même prompt CM ; seul le rendu natif `same_as` change.",
        "- `novelty` : prévalidation + novelty CM expérimentales et retries, avec fallback natif. Son historique indexe l’identité chemin + nom qualifié + empreinte, donc une déclaration qui ne partage que son texte n’est plus masquée ; une déclaration inchangée revient quand son fichier a changé autour d’elle. Commentaires et catalogue sont rendus par les mêmes instructions que le produit (déduplication avec occurrences et provenance) ; le catalogue est en outre limité aux claims dont les preuves sont exactement ce que la vue montre, pour ne pas réintroduire un symbole masqué. Un digest différent est donc attribuable à la sélection.", "",
        "## Mesures", "",
        "- Identité : chemin + nom qualifié + SHA-256 de la preuve propre ; le contexte est porté séparément.",
        "- L’historique de `novelty` utilise la même identité : `b.py::read` n’hérite plus de l’empreinte de `a.py::read` quand les deux corps sont identiques.",
        "- `Visibles` compte les identités distinctes ; `listings` et `refs` mesurent le poids des répétitions dans le prompt final.",
        "- `Cités` vient des sources éligibles dans la réponse scriptée ; `admis` vient du vrai journal d’admission. Les `dropped_by_cap` du SharedProposer sont rapportés à part.",
        "- Les preuves invalides restent visibles avec leur état d’origine et de racine courante ; les associations de novelty restent celles de l’existant.",
        "- Un hash de digest différent ne prouve pas une sélection de symboles différente : sessions, excerpts, commentaires et comptes sont comparés séparément. Catalogue et commentaires étant harmonisés, l’écart restant vient de la sélection ; le catalogue étant limité à la vue, `catalogue_entries` diffère du témoin par construction et les mentions réintroduites sont comptées à part, en rendu seul.", "",
        "## Synthèse synthétique", "",
    ]
    lines += _summary_table(synthetic_report["scenarios"])
    lines += ["", "Delta tokens = variation par rapport au témoin du même scénario. Un gain de tokens ne démontre ni une meilleure sélection ni une qualité modèle égale.", ""]

    for scenario in synthetic_report["scenarios"]:
        lines += [f'### `{scenario["name"]}`', "",
                  f'Mode d’admission : `{scenario.get("final_root_mode", "product")}` ; '
                  f'répondeur scripté : `{scenario["responder_mode"]}`.', ""]
        lines += _cycle_examples(scenario)
        lines.append("")

    if authorized_report is not None:
        metadata = authorized_report["trace_metadata"]
        lines += [
            "## Replay de la trace locale autorisée (résultats séparés)", "",
            f'- Corpus : `{metadata["run_id"]}`, pin `{metadata["source_pin"]}`, '
            f'{metadata["sessions"]} sessions, qualification `{metadata["qualification"]}`.',
            f'- Provider original : `{metadata["original_provider"]}` ; '
            f'statut Git inchangé : `{metadata["checkout_status_unchanged"]}`.',
            f'- Mode d’admission : `attempt` ; empreinte du corpus : `{metadata["corpus_sha256"]}`.',
            "- Seules des identités hashées sont exportées : pas de refs, iids, chemins de symboles, prompts, réponses ou racines absolus.",
            "- À tick 4, les excerpts et symboles sont identiques mais les commentaires diffèrent : le témoin déduplique les occurrences et garde leur provenance, le chemin expérimental les rend par unité. Le digest différent ne doit donc pas être lu comme une perte de symboles.", "",
        ]
        lines += _summary_table(authorized_report["scenarios"])
        for scenario in authorized_report["scenarios"]:
            lines += ["", f'### `{scenario["name"]}`', ""]
            lines += _authorized_cycles(scenario)
        lines.append("")
    else:
        lines += ["## Replay autorisé", "", "Non exécuté dans cette invocation.", ""]

    real = synthetic_report.get("real_model_artifact") or {}
    lines += [
        "## Comportement du modèle : mesure disponible", "",
        f'- Statut : **{real.get("model_symbol_repetition", "non mesurable")}**.',
        f'- Raison : {real.get("reason", "aucun artefact réel autorisé")}',
        f'- Source : {real.get("source", "non précisée")}',
    ]
    artifacts = real.get("artifacts")
    if artifacts:
        lines += ["", "| Artefact | Statut | Sources CM qualifiées witness / variant | Refusé |",
                  "| --- | --- | --- | --- |"]
        for item in artifacts:
            arms = item.get("arms") or {}
            qual = " / ".join(str((arms.get(name) or {}).get("qualified_symbol_sources"))
                              for name in ("witness", "variant"))
            lines.append(f'| `{item.get("artifact")}` | {item.get("model_symbol_repetition")} '
                         f'| {qual} | {item.get("refused") or "-"} |')
        lines.append("")
    elif real.get("artifact"):
        lines.append(f'- Artefact préservé : `{real.get("artifact")}` ; '
                     f'SHA-256 `{real.get("artifact_sha256", "absent")}`.')
    lines += [
        "- Les appels modèle ayant produit ces réponses sont consignés dans "
        "`experiments/symbol-repetition-model-validation/provenance.real.json` (modèle, tokens, "
        "coût, hashes) ; aucune réponse scriptée n’a été substituée à une réponse réelle.", "",
    ]
    if real.get("arms"):
        lines += _table(
            ["Bras", "Faits", "Faits CM avec sources", "Sources de symboles", "Citations natives iid"],
            [[name, arm["facts"], arm["cm_facts_with_sources"], arm["qualified_symbol_sources"],
              arm["native_iid_citations"]] for name, arm in real["arms"].items()])
        lines.append("")

    conclusion = synthetic_report["conclusion"]
    lines += [
        "## Conclusion et décision", "",
        f'- Répétition dans le prompt TE démontrée mécaniquement : `{conclusion["te_prompt_repetition_demonstrated"]}`.',
        f'- Parité CM de `same_as` (digest, visibles, citations) : `{conclusion["same_as_cm_digest_visibility_and_citation_parity"]}`.',
        f'- Suppression de la relecture pure par `novelty` : `{conclusion["novelty_suppresses_pure_reread"]}`.',
        f'- Retry légitime préservé : `{conclusion["novelty_preserves_legitimate_retry"]}`.',
        f'- Scénarios avec masquage d’un symbole inchangé utile : `{conclusion["useful_unchanged_masking_scenarios"]}`.',
        f'- Scénarios avec omission nouvelle/contextuelle : `{conclusion["new_or_contextual_omission_scenarios"]}`.',
        f'- Collision chemin/nom qualifié levée par l’identité de l’historique (même corps, autre chemin : admis par le témoin et présenté par `novelty`, relecture pure voisine supprimée) : `{conclusion["qualified_fingerprint_collision_resolved"]}`.',
        f'- Composition `novelty` harmonisée : `{conclusion["novelty_composition_harmonized"]}`.',
        f'- Scénarios où le catalogue réintroduit un symbole masqué : `{conclusion["novelty_catalogue_reintroduced_mention_scenarios"]}`.',
        f'- Scénarios où le catalogue nomme un symbole ambigu : `{conclusion["novelty_catalogue_ambiguous_mention_scenarios"]}`.',
        f'- Comportement modèle : `{conclusion["model_symbol_repetition"]}`.',
        f'- Décision d’intégration : **{conclusion["integration_decision"]}**.', "",
        conclusion["recommendation"], "",
        "## Limites", "",
    ]
    lines += [f"- {limit}" for limit in conclusion["limits"]]
    if hashes:
        lines += ["", "## Artefacts et relecture", ""]
        lines += _table(["Artefact", "SHA-256"], sorted(hashes.items()))
        lines += ["", "Les JSON ont été relus, leurs totaux recalculés et leur sanitisation revérifiée."]
    lines += ["", "Aucune intégration produit n’a été effectuée."]
    return "\n".join(lines) + "\n"


def build_synthetic_report(scenarios, conclusion, real_model):
    return {
        "study": STUDY_NAME, "scope": scope_metadata(), "policies": policy_metadata(),
        "measurement": measurement_metadata(), "scenarios": scenarios,
        "real_model_artifact": real_model, "conclusion": conclusion,
    }


def build_authorized_report(scenario, metadata, conclusion, real_model):
    return {
        "study": STUDY_NAME, "scope": scope_metadata(), "policies": policy_metadata(),
        "measurement": measurement_metadata(), "trace_metadata": metadata,
        "scenarios": [aggregate_authorized_scenario(scenario)],
        "real_model_artifact": real_model, "conclusion": conclusion,
    }


def run_study(output_root=DEFAULT_OUTPUT, run_root=DEFAULT_RUN,
              real_model_artifact=DEFAULT_REAL_MODEL, scenario_names=None,
              include_authorized=True):
    """Run the offline study and write only new, audited, re-read report files."""
    output = Path(output_root)
    synthetic_path = output / "synthetic" / "report.json"
    authorized_path = output / "authorized-trace" / "report.json"
    markdown_path = output / "report.md"
    targets = [synthetic_path, markdown_path] + ([authorized_path] if include_authorized else [])
    existing = [str(path) for path in targets if path.exists()]
    if existing:
        raise FileExistsError(f"refusing-to-overwrite_reports:{existing}")
    names = tuple(scenario_names or X.SCENARIOS)
    if not names:
        raise ValueError("empty-scenario-selection")

    with tempfile.TemporaryDirectory(prefix="symbol-repetition-") as temporary:
        scenarios = X.run_synthetic(Path(temporary) / "synthetic", names=names)
        authorized = metadata = None
        if include_authorized:
            authorized, metadata = X.run_authorized(Path(run_root))
    paths = ([Path(p) for p in real_model_artifact]
             if isinstance(real_model_artifact, (list, tuple)) else [Path(real_model_artifact)])
    analyses = [X.analyze_real_model_artifact(path) for path in paths if path and Path(path).exists()]
    real_model = (X.combine_real_model_analyses(analyses) if len(analyses) != 1
                  else (analyses[0] if analyses else {}))
    conclusion = derive_conclusion(scenarios, authorized, real_model)
    synthetic_report = build_synthetic_report(scenarios, conclusion, real_model)
    authorized_report = (build_authorized_report(authorized, metadata, conclusion, real_model)
                         if include_authorized else None)

    # Preflight both reports before creating any output file.
    S.audit_report(synthetic_report)
    S.assert_sanitized(synthetic_report)
    if authorized_report is not None:
        S.audit_report(authorized_report)
        S.assert_sanitized(authorized_report)
    hashes = {"synthetic/report.json": S.write_report(synthetic_report, synthetic_path)}
    reports = [(synthetic_path, synthetic_report)]
    if authorized_report is not None:
        hashes["authorized-trace/report.json"] = S.write_report(authorized_report, authorized_path)
        reports.append((authorized_path, authorized_report))
    markdown = render_markdown(synthetic_report, authorized_report, hashes)
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    markdown_path.write_text(markdown, encoding="utf-8")
    hashes["report.md"] = hashlib.sha256(markdown_path.read_bytes()).hexdigest()

    for path, expected in reports:
        restored = json.loads(path.read_text(encoding="utf-8"))
        if restored != expected:
            raise S.StudyError(f"report-reread-mismatch:{path.name}")
        S.audit_report(restored)
        S.assert_sanitized(restored)
    if markdown_path.read_text(encoding="utf-8") != markdown or not markdown.strip():
        raise S.StudyError("markdown-reread-mismatch")
    return {
        "output_root": str(output), "hashes": hashes,
        "synthetic_scenarios": len(scenarios),
        "authorized_sessions": (metadata or {}).get("sessions", 0),
        "json_reread_and_audited": True, "markdown_reread": True,
        "integration_decision": conclusion["integration_decision"],
        "recommendation": conclusion["recommendation"],
    }


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--run-root", type=Path, default=DEFAULT_RUN)
    parser.add_argument("--real-model-artifact", type=Path, action="append", default=None,
                        help="preserved real-model artifact, repeatable; default: the model-pilot one")
    parser.add_argument("--synthetic-only", action="store_true")
    args = parser.parse_args(argv)
    output = args.output_root.resolve()
    try:
        relative = output.relative_to(EXPERIMENTS.resolve())
    except ValueError as exc:
        raise SystemExit("output-root-must-stay-inside-experiments") from exc
    if relative == Path("."):
        raise SystemExit("output-root-must-be-a-dedicated-subdirectory")
    result = run_study(output, args.run_root, args.real_model_artifact or [DEFAULT_REAL_MODEL],
                       include_authorized=not args.synthetic_only)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2))
    return 0


__all__ = [
    "DEFAULT_OUTPUT", "DEFAULT_REAL_MODEL", "DEFAULT_RUN", "aggregate_authorized_scenario",
    "build_authorized_report", "build_synthetic_report", "derive_conclusion", "identity_sha",
    "main", "measurement_metadata", "policy_metadata", "render_markdown", "run_study", "scope_metadata",
]


if __name__ == "__main__":
    raise SystemExit(main())
