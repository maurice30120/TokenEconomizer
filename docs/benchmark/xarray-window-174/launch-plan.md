# Plan de lancement à approuver — série xarray courte, deux bras, développement (#197 / #174)

Statut : **soumis à l'accord du mainteneur. Rien n'a été dépensé : 0 appel modèle, 0 image
téléchargée.**

Ce document est celui auquel un accord s'écrit. Il énonce le modèle envisagé, le plan d'exécution,
l'estimation de dépense avec sa base, et le plafond demandé. Il vient du préflight gratuit dont les
mesures sont dans [`README.md`](README.md) et [`preflight.json`](preflight.json) ; il ne les
remplace pas.

## 1. Ce qui serait exécuté

| Dimension | Valeur | Source |
| --- | --- | --- |
| Modèle | `deepseek-v4-1-flash-1017`, `--thinking high` | seul modèle tarifé par `tokeneconomizer/api_pricing.py`, et celui de #166 sur cette lane |
| Lane | `vibe/te_harness.vibe_swebench:make_runner/historical-no-plugin` | `experiments/qualification.json` (voir §6 : `qualified: false`) |
| Protocole | `historical-no-plugin`, plugin **absent** | `te_bench.comparative.PROTOCOL` |
| Mode | **développement** (`--development`) | la lane n'est pas qualifiée : développement par construction |
| Fenêtre | `pydata/xarray`, positions **12 à 21** du manifeste TE, dans cet ordre | `selection.json` |
| Bras | `baseline`, `code-memory-only` | `te_bench.mechanism_arms.FOUR_ARMS` |
| Seed | **0** | spec #174 |
| Passes | **1** (`--cycles 1`) | un passage sur les dix tâches |
| Conversations | **1 par tâche, sans retry** | `comparative.CONVERSATIONS_PER_TASK` |
| Task-runs | **20** (10 tâches × 2 bras) | fenêtre × bras |
| Cadence du proposeur | **5**, sans forcer le premier cycle | `mechanism_arms.PROPOSE_EVERY` |
| Ticks attendus dans le bras Code Memory | **2**, aux 4ᵉ et 9ᵉ conversations terminées | `window_preflight.proposer_ticks` |

La fenêtre est celle que la spec a choisie pour que les énoncés se recoupent autour des index et
des MultiIndex : le premier tick du proposeur tombe sur la **4ᵉ** conversation terminée, donc les
tâches **5 à 10** de la fenêtre lui sont postérieures, et une entrée admise là peut être délivrée
plus tard dans la même série. (La tâche 4 est celle du premier tick, pas une tâche qui le suit.)

## 2. Estimation de dépense

**Unité** : un *task-run* = une tâche dans un bras, une conversation, aucun retry ; les ticks du
proposeur sont comptés à part, par conversation terminée.

| Poste | Montant | Base |
| --- | --- | --- |
| Agent, bras `baseline` | 10 × **0,022744 USD** = 0,227440 USD | moyenne mesurée par task-run sur cette lane et ce modèle dans le corpus commité `experiments/tests/fixtures/vibe-20261206-rows.jsonl` (21 task-runs) |
| Agent, bras `code-memory-only` | 10 × **0,022801 USD** = 0,228010 USD | même corpus, 21 task-runs |
| Proposeur | 2 ticks × 5 690,9033 tokens × 1,20 USD/M = **0,013658 USD** | volume par tick du même corpus, tarifé au tarif **le plus cher** publié (`MISTRAL_RATES[...]['output']`) : c'est une borne haute |
| **Total estimé** | **0,469108 USD** | somme des trois lignes |

**C'est un ordre de grandeur, pas un devis.** Le corpus est du travail Web-Bench `calculator` : une
tâche SWE-bench est plus grosse, donc 0,47 USD est un plancher à lire comme un ordre de grandeur.
Deux garde-fous :

- les prix viennent de `tokeneconomizer/api_pricing.py` (`https://docs.mistral.ai/inference/pricing`,
  vérifié le 2026-12-06), jamais d'un tarif de mémoire ;
- contre-vérification indépendante : les dix tâches Django de #166 sur la même lane et le même
  modèle ont coûté **0,2180 USD** (`baseline`) et **0,1950 USD** (`code-memory-only`), soit
  0,4130 USD pour vingt task-runs — le même ordre que 0,4691 USD. #166 publie aussi 0,6502 USD de
  dépense totale sur un plafond de 15 USD ; ce module ne décompose pas cet écart et ne s'en sert
  pas.

Le grading (grader officiel sur l'hôte), les téléchargements d'images et le démon Docker ne sont
pas de la dépense modèle et ne sont pas dans ce chiffre.

## 3. Plafond demandé

**5,00 USD**, soit un peu plus de dix fois l'estimation (= 10,7×) et un tiers du plafond de 15 USD
que #166 a consommé à hauteur de 0,6502 USD.

Un plafond n'est pas une prévision : c'est le maximum qu'un run surprenant a le droit de coûter
avant l'arrêt. Le dépasser demande un nouvel accord, pas un prélèvement sur la ligne suivante.

## 4. La commande exacte

```bash
cd <ce dépôt>
export MISTRAL_API_KEY="$(security find-generic-password -s ai.mistral.vibe -a MISTRAL_API_KEY -w)"
env PYTHONPATH=experiments:. \
  VIBE_BIN=<arbre Linux Vibe 3.2.1> \
  TE_SWEBENCH_GRADING=<data>/te136-derived/grading.json \
  TE_SWEBENCH_REPO=<site-packages contenant swebench==3.0.0> \
  TE_SWEBENCH_MAX_CPUS=8 \
  <python> -m te_harness.four_arm_qualification \
  --repo pydata/xarray --positions 12-21 --seed 0 \
  --arm baseline --arm code-memory-only \
  --cycles 1 --development \
  --agent vibe --runner te_harness.vibe_swebench:make_runner \
  --model deepseek-v4-1-flash-1017 \
  --state-root /tmp/te174-run/state --results-root /tmp/te174-run/results \
  --tasks-file <data>/swebench/swebench_tasks.json \
  --out <data>/xarray-window-174-run.json
```

`<python>` est un interpréteur portant les pins du harnais ; `<data>` est un répertoire **hors du
dépôt** (les images, le fichier de tâches, la table de grading et le document de run n'y entrent
jamais). Le préflight de ce dépôt a été produit avec `python -m te_harness.window_preflight`, qui
n'exécute rien.

Prérequis, chacun absent de cet hôte aujourd'hui (détail et mesure dans le
[`README.md`](README.md) §7) :

1. les **dix images officielles** de tâche, sur un hôte où les tirer est une décision assumée ;
2. le **fichier de tâches** du driver (`{instance_id, repo, problem_statement}`), écrit par
   `experiments/scripts/export_swebench_tasks.py --out-dir <data>/swebench` — exige le paquet
   `datasets` et les deux splits SWE-bench épinglés ;
3. la **table de grading** liée par `TE_SWEBENCH_GRADING`, écrite par
   `experiments/scripts/derive_te_grading.py` depuis les deux exports épinglés (profil dérivé
   d'ADR 0007, §§5 du README) ;
4. un **CLI Vibe** dont `--version` est dans `("3.2.0", "3.2.1")` : celui de cet hôte est `3.2.3`
   et serait refusé par `vibe.require_install()`.

## 5. Ce que cet accord couvrirait, et ce qu'il ne couvre pas

**Couvrirait** : ce modèle, cette fenêtre de dix tâches, ces deux bras, un seed, une passe, ce
plafond de 5 USD, un seul enregistrement de grading documenté.

**Ne couvrirait pas** : un retry, une deuxième passe, un autre dépôt, un autre bras, une
prolongation de la fenêtre, une relance après un arrêt, ni aucune forme de nouvelle série payante.
Chacun demande son propre accord.

## 6. Arrêt et reprise

- **Arrêt** à la fin des dix tâches de la fenêtre, quels que soient les résultats ; à la première
  preuve qu'une tâche a consommé plus d'une conversation ; si la dépense approche le plafond.
- **Reprise** : le fichier d'état du runner reprend une cellule qui n'a rien dépensé. Une tâche qui
  a consommé sa conversation est terminale et n'est jamais rejouée.
- **Diagnostics** : les lignes de tâche, captures, refus, admissions et livraisons sont le sujet des
  tickets suivants de la spec ; ce plan ne les produit pas et ne les juge pas.

## 7. Les portes, telles qu'elles répondent aujourd'hui

| Porte | Question | Réponse enregistrée |
| --- | --- | --- |
| `te_bench.qualification` | cette lane peut-elle tourner ? | `unqualified-lane` ; `qualified: false`, `campaign: false` ; `development: true` autorise un run de **développement** seulement |
| `te_harness.campaign_plan` | ce document peut-il dépenser ? | le plan commité est **`incomplete`** et n'autorise aucune campagne ; en développement il **n'est pas consulté** (#157), et ce plan-ci n'est pas un plan de campagne |

Autrement dit : rien de ce qui est demandé ici n'ouvre une campagne, et aucun résultat de cette
série ne pourra être présenté comme une qualification.

## 8. Approbation

Rempli le **14 décembre 2026** : l'accord a été donné sur ce plan, et la série a été exécutée sous ce
plafond. Son rapport est [`run-199.md`](run-199.md), et c'est lui qui publie la dépense constatée.

- Modèle approuvé : `deepseek-v4-1-flash-1017` (celui qui a tourné)
- Estimation acceptée (0,469108 USD, ordre de grandeur) : **oui**
- Plafond approuvé : **5,00 USD** (demandé : 5,00 USD)
- Date et référence de l'accord : **14 décembre 2026**,
  [issue #199](https://github.com/maurice30120/TokenEconomizer/issues/199)

## 9. La révision soumise, et ce que cette soumission ne fait pas

C'est la partie que le ticket #199 demande : épingler une révision qui contient #138, #189 et les
diagnostics requis, et soumettre ce plan à l'accord. **Rien n'a été exécuté au moment de cette
soumission : 0 appel modèle, 0 image téléchargée, 0 USD.** Ce qui a suivi est enregistré à la fin de
cette section, et ne modifie ni le plan ni la révision épinglée.

| Élément | Valeur |
| --- | --- |
| Révision épinglée | `2a4c2d697e183d92503c48fd3870ebc7a2814796` (`2a4c2d6`), tête de `integration/174-shell-reads` au moment de la soumission |
| #138, preuve symbolique obligatoire | `ea1c447` est un ancêtre de la révision épinglée |
| #189, Knowledge devient Code Memory | `cfdd462` est un ancêtre |
| #190, capture à l'instant de la lecture | `7194fee` est un ancêtre, et `tokeneconomizer/code_memory/capture.py` y est présent |
| #196, diagnostics de la chaîne | `experiments/scripts/replay_code_memory_chain.py` y est présent |
| #197, préflight et ce plan | `experiments/te_harness/window_preflight.py` y est présent, avec ce paquet |
| Accord donné | **14 décembre 2026**, [issue #199](https://github.com/maurice30120/TokenEconomizer/issues/199) (§8) |
| Exécution | série exécutée depuis `13da13f`, un checkout qui **contient** la révision épinglée ci-dessus ; rapport : [`run-199.md`](run-199.md) |
| Dépense de la soumission | **0 USD**, **0** appel modèle |

Ces quatre faits de révision se vérifient hors ligne, sans réseau et sans exécuter quoi que ce soit :

```bash
git merge-base --is-ancestor ea1c447 2a4c2d6 && echo "#138: ancêtre"
git merge-base --is-ancestor cfdd462 2a4c2d6 && echo "#189: ancêtre"
git merge-base --is-ancestor 7194fee 2a4c2d6 && echo "#190: ancêtre"
git cat-file -e 2a4c2d6:experiments/scripts/replay_code_memory_chain.py && echo "#196: présent"
```

Un document ne peut pas nommer dans son propre contenu la révision que son commit crée : la révision
épinglée est donc celle sur laquelle le plan a été vérifié, et la section que vous lisez a été
ajoutée par le commit immédiatement au-dessus d'elle, sans toucher au plan ni au code. Une révision
épinglée ne se remplace pas toute seule : elle ne change qu'avec un nouvel accord.

**Ce que cette soumission ne fait pas** : elle n'exécute aucune tâche, ne tire aucune image, ne
modifie ni le modèle, ni la fenêtre, ni les bras, ni le plafond. Les quatre prérequis du §4 restent
absents de cet hôte, et chacun demande une décision qui n'est pas la mienne. La série reste en mode
développement : aucun résultat ne pourra être présenté comme une qualification.

**Ce qui a suivi la soumission, sans la réécrire.** L'accord a été donné le **14 décembre 2026**
([issue #199](https://github.com/maurice30120/TokenEconomizer/issues/199)) ; la série a été exécutée
depuis un checkout à `13da13f`, qui contient la révision épinglée ci-dessus, et son rapport est
[`run-199.md`](run-199.md). Un seul paramètre du §4 n'a pas été tenu, et c'est un fait d'hôte :
**`TE_SWEBENCH_MAX_CPUS=4` au lieu de `8`**, le démon refusant `docker run --cpus=8` sur une VM de
4 CPU (« range of CPUs is from 0.01 to 4.00, as there are only 4 CPUs available ») ; le
`run_config.json` de chacune des vingt tâches porte `cpu_limit: "4"`. C'est enregistré ici plutôt que
corrigé dans la commande du §4, que d'autres tickets citent. Ni le modèle, ni la fenêtre, ni les
bras, ni le plafond, ni la révision épinglée n'ont bougé.
