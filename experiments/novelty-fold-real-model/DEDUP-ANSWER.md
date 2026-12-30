# Réponse courte : le filtre évite-t-il les doublons ?

**Oui pour les répétitions dans les prompts et les réadmissions CM. Non démontré pour les doublons stockés : le témoin avait déjà zéro doublon actif exact.**

**Décision révisée : `adopt_for_further_validation`** — retenir novelty pour de nouveaux essais appariés, sans adoption production. Je ne décide plus `defer` uniquement faute de gain de tokens.

> **Dernier ajout (19 décembre 2026) : le nouveau run réel mesure −16,85 % de tokens totaux.** Voir l’addendum en fin de document ; le run initial (+4,4 %) est conservé ci-dessous pour comparaison.

## Nombres par scénario et cycle

`W → N` = témoin sans filtre → variante novelty. `Intra` = listings répétés dans le même prompt ; `inter` = listings déjà vus au cycle précédent. Les deux mesures se recouvrent et ne s’additionnent pas.

| Scénario | Cycle | Prompt intra W → N | Prompt inter W → N | Réadmissions CM W → N | Admissions CM W → N |
|---|---:|---:|---:|---:|---:|
| `pure_reread` | 2 | 2 → 2 | 0 → 0 | 0 → 0 | 2 → 2 |
| `pure_reread` | 5 | 8 → 0 | 10 → 0 | 2 → 0 | 2 → 0 |
| `pure_reread` | 8 | 14 → 0 | 16 → 0 | 0 → 0 | 0 → 0 |
| `new_comment` | 2 | 2 → 2 | 0 → 0 | 0 → 0 | 2 → 2 |
| `new_comment` | 5 | 8 → 0 | 10 → 2 | 2 → 2 | 2 → 2 |
| `new_comment` | 8 | 14 → 0 | 16 → 0 | 0 → 0 | 0 → 0 |
| `qualified_collision` | 2 | 2 → 2 | 0 → 0 | 0 → 0 | 2 → 2 |
| `qualified_collision` | 5 | 8 → 0 | 10 → 2 | 2 → 0 | 2 → 2 |
| `qualified_collision` | 8 | 20 → 0 | 24 → 0 | 0 → 0 | 0 → 0 |

## Totaux et stock réellement enregistré

| Mesure | Témoin | Novelty | Lecture |
|---|---:|---:|---|
| Listings répétés intra-prompt | 78 | 6 | −72 (−92,3 %) |
| Listings répétés inter-cycles | 86 | 4 | −82 (−95,3 %) |
| Identités CM réadmises | 6 | 2 | −4 (−66,7 %) ; ce ne sont pas des nouvelles entrées dupliquées |
| Identités CM admises | 12 | 10 | admissions, pas entrées actives |

| Scénario | Entrées actives finales W → N | Doublons exacts actifs W → N | Information utile |
|---|---:|---:|---|
| `pure_reread` | 1 → 1 | 0 → 0 | relation et A-17 conservées dans les deux |
| `new_comment` | 1 → 1 | 0 → 0 | contexte public/entry perdu dans **les deux** bras ; pas une perte différentielle de novelty |
| `qualified_collision` | 1 → 2 | 0 → 0 | b.py/B-42 perdu par le témoin (`uncovered-file`, puis `symbol-absent`), conservé par novelty ; gain non causal sur un seul draw |

Aucun symbole-preuve n’apparaît dans plusieurs entrées actives dans les six bras. Les règles d’admission/révision du témoin sont déjà actives (`revise-noop` observé) : le zéro stocké ne prouve donc pas un effet propre de novelty.

## Coût comparable, séparément

Les tokens totaux augmentent de **109 083 à 113 853** (**+4 770**, **+4,4 %**).
- Deltas par scénario : `pure_reread` −1 609 ; `new_comment` +2 729 ; `qualified_collision` +3 650.
- Entrée : 91 662 → 85 076 ; sortie : 17 421 → 28 777. La hausse de sortie est importante et la variabilité n’est pas quantifiée.
- Coût monétaire rapporté : 0,0 USD dans les deux bras ; cela ne démontre pas une consommation équivalente ailleurs.
- Un draw par bras/tick, température 1.0, sans seed exposé : la comparabilité de coût n’est **pas démontrée**, mais elle n’annule pas le succès de déduplication.

## Conclusion probante

- **Prouvé sur ces fixtures** : forte suppression des listings répétés et des réadmissions, sans perte utile différentielle observée.
- **Non prouvé** : réduction des doublons stockés (zéro déjà au témoin), conservation absolue de toute information utile (échec commentaire dans les deux bras), équivalence de coût et généralisation causale.
- **Recommandation** : poursuivre les essais appariés de novelty ; ne pas l’adopter en production sur cette seule campagne.

Les journaux bruts et sorties de sessions sont conservés localement et ne sont pas inclus dans cette PR. Ces résultats ne sont donc pas vérifiables indépendamment à partir de ce seul dépôt.

## Addendum — run réel du 19 décembre 2026

Run exécuté sur `6d01f3e` avec `mistral-5-0-flash` (Vibe 3.2.7), avec un plafond autorisé de 2 USD. Les 18 appels ont répondu ; les totaux ci-dessous ont été recalculés directement depuis les `export.json`, puis comparés aux journaux d’appels.

| Scénario | Tokens témoin | Tokens novelty | Δ novelty − témoin |
|---|---:|---:|---:|
| `pure_reread` | 46 919 | 35 254 | −11 665 (−24,86 %) |
| `new_comment` | 35 314 | 34 896 | −418 (−1,18 %) |
| `qualified_collision` | 44 796 | 35 478 | −9 318 (−20,80 %) |
| **Total** | **127 029** | **105 628** | **−21 401 (−16,85 %)** |

- Entrée : 93 360 → 86 563 tokens (**−6 797**, **−7,28 %**).
- Sortie : 33 669 → 19 065 tokens (**−14 604**, **−43,38 %**).
- Coût monétaire rapporté : 0,0 USD dans les deux bras ; cela ne généralise pas à un autre compte ou fournisseur.
- Intégrité : 18 Sessions et 18 réponses distinctes, parité du premier prompt sur les trois scénarios, aucune erreur de provenance ni divergence de paramètres modèle.
- Qualité : le rapport automatique recommande `adopt_for_further_validation`, jamais l’adoption production ; `new_comment` compte 4 régressions de réponse dans son tableau de qualité.
- Comparabilité : un draw par bras/tick, température 1.0, sans seed exposé. Le run initial mesurait +4,4 % de tokens totaux ; ce nouveau run ne démontre donc pas un gain stable ni causal.

### Mesure hors ligne associée

Le benchmark synthétique donne **60 459 → 52 918 tokens de prompt estimés** (**−7 541**, **−12,47 %**) et **72 224 → 61 357 tokens effectifs estimés** (**−10 867**, **−15,05 %**). Ce sont des estimations `regex-v1` avec réponses scriptées, pas des tokens facturés. Les scripts hors ligne et les tests ciblés passent.

Les artefacts de ce run sont conservés localement sous `experiments/.native-runs/token-savings-real-run/` (répertoire ignoré par Git), notamment `report.md`, `evidence-summary.json` et les exports. Ils ne sont pas versionnés ; les chiffres ajoutés ici ne sont donc pas indépendamment vérifiables depuis le seul dépôt.
