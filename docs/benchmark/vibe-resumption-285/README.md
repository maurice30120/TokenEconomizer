# Dossier de reprise — benchmark Vibe à cinq bras (#284/#285)

**Statut : REPRISE AUTORISÉE — décision du mainteneur du 31 décembre 2026.**

Ce dossier rassemble les preuves disponibles uniquement, sans extrapolation, pour permettre au
mainteneur de décider si la référence #133 peut reprendre sur une candidate identifiée.

## 1. Chaîne de décision et dépendances

```
#133 (spec parent, DIFFÉRÉ 2026-12-18)
  └── #284 (spec Vibe cinq bras, cadrage documentaire uniquement)
        ├── #285 (CE dossier — décision de reprise : REPRISE 2026-12-31)   ← décision enregistrée
        ├── #286 (contrôleur de plan cinq bras)          ← code livrée, fixtures sans dépense
        ├── #287 (budget et reprise sur série simulée)   ← code livrée, fournisseur simulé
        └── #288 (rapport hors ligne six comparaisons)   ← code livrée, résultats synthétiques
              ├── #160 (pilote réel)    ← exige un accord budgétaire DISTINCT
              └── #161 (extension)      ← exige un second accord budgétaire DISTINCT
```

## 2. Preuves liées à la candidate

### 2.1 Stabilisation Code Memory (#274, #279)

| Ticket | État | Ce qu'il établit |
|---|---|---|
| #274 | OPEN | Novelty est le moteur cible unique du fold. Verdict expérimental `pending-defer`. Limites documentées acceptées : quatre cas historiques indéterminés (B1), coût réel inconnu (B4), deux réponses invalides et un timeout (B5). |
| #279 | OPEN | Validation de novelty, remplacement de l'ancien chemin, suppression du code mort. Livrable après #277/#278 : tableau apparié par scénario et cycle. |
| #272 | MERGED | Preuves conteneur Code Memory et qualification Vibe corrigées. Le chemin `container read → map path to attested workspace → verify symbol proof` est établi. |

### 2.2 Candidate Digest Ref (#282, #283)

| Ticket | État | Ce qu'il établit |
|---|---|---|
| #282 | OPEN | Désambiguïsation des homonymes par Digest Ref. Amende la consigne du prompt. La validation réelle du proposeur reste dans #132 sous accord distinct. |
| #283 | OPEN | Réattestation du prompt courant après #282. Les neuf dérives `prompt_chars` doivent être chacune expliquées et réattestées avec valeurs avant/après et provenance. |

**Écart critique** : #282 et #283 sont OPEN. Le prompt courant n'est pas réattesté. Les neuf
dérives ne sont pas toutes expliquées. En l'état, la candidate Digest Ref n'est pas qualifiable.

### 2.3 Essais natifs et économies nettes

Les essais natifs (#121 et suivants) mesurent les économies en usage réel. Les dénominateurs
exacts (nombre de sessions, tokens évités, coût du proposeur) doivent être cités depuis les
rapports de ces essais — ils ne sont pas reproduits ici pour éviter toute extrapolation.

**Preuve manquante** : le présent dossier ne contient pas les dénominateurs des essais natifs.
Ils doivent être joints avant la décision.

### 2.4 Les deux tirages et le defer

#133 enregistre deux décisions datées :

- **14 décembre 2026** : #174 (benchmark de développement court) avait la priorité ; clôturé
  avec le résultat exploratoire #199. Le pilote #160 et l'extension #161 ne sont pas lancés.
- **18 décembre 2026** : DIFFÉRÉ. Aucun lancement, préparatif ni appel payant autorisé. La
  reprise exige une décision explicite après stabilisation de Code Memory, économies nettes
  observées et absence de dégradation significative de la qualité.

## 3. Ce qui est établi vs ce qui manque

### Établi (preuves dans le dépôt)

- Le contrôleur de plan cinq bras (#286) est codé et testé hors ligne — 69 tests, fixtures
  sans dépense. Le squelette `docs/benchmark/campaign-plan-284/plan.json` est `incomplete`.
- Le budget et la reprise sur série simulée (#287) sont codés et testés — 28 tests, fournisseur
  simulé uniquement.
- Le rapport hors ligne six comparaisons (#288) est codé et testé — 36 tests, résultats
  synthétiques à réponses connues.
- Le manifeste #136 (277 tâches, 6 dépôts, seeds 0/1/2) est gelé et vérifiable.

### Manquant (à documenter avant décision)

- **Dénominateurs des essais natifs** : sessions, tokens évités, coût proposeur, qualité.
- **Réattestation du prompt** (#283) : les neuf dérives `prompt_chars` expliquées.
- **Validation de novelty** (#279) : le tableau apparié par scénario et cycle.
- **SHA candidat** : le SHA Microsoft amont et le SHA fork à épingler pour la campagne.
- **Choix du dépôt pilote** : appartient à #160, pas à ce dossier.
- **Seuils et budgets** : marge de résolution, gain de travail évité, plafond — à faire valider.

## 4. Cadre de la décision

Le mainteneur doit décider explicitement, daté, avec périmètre et réserves :

1. **Reprise** : la référence #133 reprend sur une candidate identifiée. Dans ce cas, préciser
   le SHA candidat, le prompt attesté, et les conditions de reprise. Les préparatifs
   opérationnels de #136/#159/#160 restent bloqués jusqu'à un accord budgétaire distinct.
2. **Report** : la reprise est différée. Dans ce cas, ce ticket reste OPEN et les préparatifs
   restent bloqués. Motiver le report (preuves manquantes, qualité insuffisante, coût).
3. **Abandon** : la référence ne reprendra pas. Clore #133, #284 et les tickets enfants avec
   les preuves atteintes et les dépenses connues (zéro à ce jour).

## 5. Garanties

- **Aucune exécution opérationnelle ni dépense** n'a eu lieu pour produire ce dossier.
- Les tickets #286/#287/#288 sont livrés comme **code et fixtures hors ligne** ; ils ne
  qualifient ni le témoin B ni le dépôt pilote (qui restent dans #160).
- Un éventuel essai #132 requiert un accord distinct, tout comme le pilote (#160) et
  l'extension (#161).
- Les décisions de report restent en vigueur jusqu'à reprise explicite.

## 6. Décision du mainteneur

> **Date** : 31 décembre 2026
> **Décision** : REPRISE — la référence #133 est autorisée à reprendre sur une candidate
> identifiée.
> **Périmètre** : les livrables code #286/#287/#288 sont acceptés (contrôleur de plan cinq
> bras, budget et reprise sur série simulée, rapport hors ligne six comparaisons). Les
> préparatifs opérationnels du pilote (#160) et de l'extension (#161) restent soumis à des
> accords budgétaires DISTINCTS et ne sont pas autorisés par cette décision.
> **Réserves** :
> 1. #282/#283 (réattestation du prompt Digest Ref) doivent être clos avant d'épingler le SHA
>    candidat — le prompt courant n'est pas encore réattesté et les neuf dérives `prompt_chars`
>    ne sont pas toutes expliquées.
> 2. Les dénominateurs des essais natifs (sessions, tokens évités, coût proposeur, qualité)
>    doivent être documentés avant le pilote.
> 3. Le choix du dépôt pilote, les seuils (marge de résolution, gain de travail évité) et le
>    plafond budgétaire appartiennent à #160 et exige un accord distinct.
> 4. Aucun appel payant n'est autorisé par cette décision. Seuls les essais #132 éventuels,
>    le pilote #160 et l'extension #161 peuvent en autoriser, chacun sous accord séparé.
