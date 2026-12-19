# Campagne Vibe — point de pilotage (#151)

> **Cadre historique du 10 décembre, archivé le 11 décembre 2026.**
> [#151](https://github.com/maurice30120/TokenEconomizer/issues/151) n'est plus une spec active.
> Les sections ci-dessous conservent les décisions et preuves de ce chantier ; elles ne
> remplacent pas les critères actuels des issues. Le benchmark comparatif suit désormais le
> harnais historique sans plugin [#154](https://github.com/maurice30120/TokenEconomizer/issues/154),
> avec les modes de lancement [#153](https://github.com/maurice30120/TokenEconomizer/issues/153),
> la qualification [#136](https://github.com/maurice30120/TokenEconomizer/issues/136) et la campagne
> [#133](https://github.com/maurice30120/TokenEconomizer/issues/133). Les tests du plugin natif
> restent séparés dans [#121](https://github.com/maurice30120/TokenEconomizer/issues/121) ;
> digest, stock chaud et Pi relèvent respectivement de
> [#122](https://github.com/maurice30120/TokenEconomizer/issues/122),
> [#120](https://github.com/maurice30120/TokenEconomizer/issues/120) et
> [#123](https://github.com/maurice30120/TokenEconomizer/issues/123).

Décision et contrôles du **10 décembre 2026**. Aucun appel modèle payant.

> **Sélection figée ≠ exécution qualifiée.** Le manifeste des 277 tâches TE est gelé, mais #136
> reste ouverte : le contrôle négatif du grader officiel annonce un faux succès sur
> `django__django-7530`. Un workload gelé, un provider scripté ou une preuve technique sur un autre
> corpus ne qualifient pas cette campagne.
>
> **Deux profils de grading, aucun ne qualifie la campagne.** Les listes officielles restent
> intactes et leur contrôle reproduit toujours l'anomalie ; un profil **dérivé** en corrige une
> seule instance et passe ses deux contrôles sans-agent. Cela répond à la question de cohérence du
> grading, pas à celle de l'exécution : quatre bras, persistance/reprise et plusieurs cycles natifs
> sur TE restent non qualifiés.
>
> **Cette page n'autorise aucune dépense.** Elle relie des décisions, des étapes et des rapports ;
> elle ne remplace ni un plan d'exécution chiffré, ni un accord de budget, ni la qualification #136.

Point d'entrée unique de la campagne Vibe : le cadre commun, l'ordre de progression, les décisions
et les liens vers les rapports. Les volets détaillés gardent leurs critères ; cette page les nomme
et ne les recopie pas.

## Cadre

- **Aucune autorité transversale unique depuis le 11 décembre 2026.** #151 est archivée ; chaque
  sujet appartient à son propriétaire actuel : **#154** l'architecture du benchmark historique,
  **#153** / **#157** les modes de lancement, **#136** / **#158** / **#159** la qualification,
  **#133** / **#160** / **#161** la campagne, **#121** / **#152** l'intégration native du plugin,
  **#122** le digest et **#120** le stock chaud. Un volet détaillé garde ses critères techniques ;
  un passage contradictoire est signalé comme remplacé, avec un lien vers la décision qui le
  remplace. Trois registres se lisent séparément : **exigence** (un critère d'une spec active),
  **état observé** (ce qu'une mesure publiée constate) et **preuve historique** (ce qu'une page
  datée a établi dans son cadre, sans valeur de critère actuel).
- **#121**, **#122** et **#120** restent les volets détaillés — respectivement
  [Vibe, le port et le cadrage de la campagne](https://github.com/maurice30120/TokenEconomizer/issues/121),
  [la qualité du proposeur](https://github.com/maurice30120/TokenEconomizer/issues/122) et
  [le stock chaud](https://github.com/maurice30120/TokenEconomizer/issues/120). Le regroupement ne
  les ferme pas et ne remplace aucun de leurs critères. Ce que le plugin natif a été validé
  contre — versions, pins, les cinq hooks, l'Injected Block, la Relevant Knowledge, `TE_DISABLE=1`,
  Toolprune, fold, contrat, sauvegarde et livraison — est une page générée :
  [`vibe-plugin-validation-121/README.md`](vibe-plugin-validation-121/README.md). Elle est
  régénérée depuis les fichiers versionnés, refuse de publier un item qu'elle ne prouve pas, et
  publie comme non prouvés les deux items que cet hôte ne peut pas exécuter, avec ce qui leur
  manque.
- **#136 est le prérequis transversal** : sans qualification de l'exécution sur le workload TE, ni
  la référence, ni les comparaisons de campagne ne peuvent être interprétées comme des résolutions.
- **Pi reste une campagne séparée et différée** : #123, #134, #135, #145 et #147 sont hors du
  périmètre de ce cadre.
- **Le benchmark comparatif suit le harnais historique sans plugin (#154)** : les quatre bras
  partagent `experiments/scripts/run_experiment.py`, `te_bench/facade.py` et
  `te_bench/code_memory_stage.py`, une conversation par tâche et sans retry, l'état isolé par série et
  le relais Code Memory (`code_memory_after_tool`, socket unix ou port TCP de bouclage). Le plugin
  n'est ni installé ni activé sur cette voie ; ses preuves d'intégration restent séparées
  (#121/#152) et ne sont pas la mesure.
  `te_bench/comparative.py` porte ce protocole et le refuse sur une lane à deux apprenants.
  Le protocole se **sélectionne explicitement** (`--benchmark-protocol historical-no-plugin`,
  relayé par `BENCHMARK_PROTOCOL`) : le nom d'un bras ne suffit pas, car `baseline` et
  `code-memory-only` sont aussi des cellules warm-stock et appariées, inchangées par défaut.
  Le **stock gelé** est le mode de mesure de cette voie (#183) : `--warm-stock` à côté de la
  sélection valide un stock fourni, le copie sous la clé de série de la cellule et le gèle --
  aucune proposition, aucun apprentissage, aucune sauvegarde pendant le run, compteurs du
  proposeur à zéro et empreinte du stock identique avant et après. Le run déclare le protocole,
  la voie et le mode qu'il a réellement appliqués (stdout, `warm_stock_manifest.json` de la
  cellule, et `benchmark_protocol`/`lane`/`code_memory_frozen` sur chaque ligne) ; un mode gelé
  demandé sur une autre voie est refusé en la nommant, et un stock appartenant à une autre série
  est refusé en nommant les deux séries. `scripts/warm_pair.py --benchmark-protocol` porte la
  même déclaration sur la paire : le bras A sans stock, le bras B sur le stock gelé.
  Deux voies le portent : Web-Bench (`te_harness.webbench:make_runner`), dont l'agent tourne sur
  l'hôte à côté du pilote, et SWE-Bench (`te_harness.swebench:make_runner`), dont l'agent, le
  dépôt et le grader officiel tournent dans le conteneur. Le relais Code Memory est le même dans
  les deux cas (`te_bench/code_memory_channel.py`) et ne change que d'adresse : socket unix sur
  l'hôte, port TCP de bouclage derrière l'alias d'hôte du runtime dans le conteneur, parce
  qu'une socket unix montée dans un conteneur porte le chemin et non la socket (`{}` à chaque
  appel). `experiments/scripts/code_memory_docker_probe.py` atteste ce relais de bout en bout sur
  une vraie image, sans prouver que le CLI invoque le hook : cela relève d'un tour d'agent réel.
  L'absence du plugin est un **prérequis attesté** de la matrice (#148), pas une exemption :
  `claude/te_harness.webbench:make_runner/historical-no-plugin` et
  `claude/te_harness.swebench:make_runner/historical-no-plugin` sont déclarées, non qualifiées,
  `campaign: false`, donc un lancement est refusé tant qu'aucune exécution réelle ne les atteste.
  La parité avec le plugin natif reste #156.
- **Deux modes de lancement, un seul décideur (#157).** Une exécution est soit une
  **campagne**, soit un **essai de développement**, et le mode est demandé à
  `te_bench/qualification.py` — le point de décision unique — donc le pilote, le planificateur et
  les lanceurs ne peuvent pas répondre différemment. Une campagne est stricte par défaut : la voie
  doit être qualifiée pour une campagne **et** le [plan préalable](campaign-plan-151/README.md)
  doit autoriser les cellules visées. Un essai de développement est **explicite**
  (`--development`, ou `MODE=development` pour un lancement) : l'absence de qualification est
  annoncée **avant** l'exécution avec son motif, aucune bascule silencieuse vers l'hôte n'a lieu,
  aucun runner n'est substitué, et le résultat est marqué `qualification: development`, rangé sous
  `<bras>--development` et exclu de l'index officiel. Un essai de développement n'est pas une
  qualification Docker.
- **Vocabulaire.** [`GLOSSARY.md`](../../GLOSSARY.md) fait foi. Les termes employés ici y sont
  définis ; deux citations utiles, verbatim :
  **Benchmark Series** — « *An ordered run of benchmark tasks for one project, agent and model,
  arm, and seed, sharing the learning accumulated within that run.* » ;
  **Valid Series / Total Known Spend** — « *The two cost bases a report keeps apart. The Valid
  Series sums the reached, graded, usage-complete rows of the compared trajectory, and is the only
  figure two arms are comparable on.* »
  Les trois termes que ce chantier a rendus de premier ordre — **Lane**, **Campaign** et
  **Development Run** — y sont définis depuis le 11 décembre 2026, et c'est là qu'ils font foi :
  la section suivante donne leurs **commandes**, elle ne les redéfinit pas.
  Les noms des quatre bras ne sont pas du vocabulaire mais des données : leur orthographe et leur
  ordre viennent de `docs/benchmark/te-workload-136/manifest.json` → `arms`.

## Les deux modes, avec une commande chacun (#157)

Les modes eux-mêmes sont [`GLOSSARY.md`](../../GLOSSARY.md) → **Campaign** et **Development
Run** ; cette section ne donne que les commandes et ce qu'elles garantissent ici.

**`campaign` — le défaut, strict.** Le mode est `campaign` tant qu'on ne demande pas l'autre. La
voie doit être qualifiée pour une campagne, et le plan préalable doit couvrir les cellules : un
plan absent, incomplet, incohérent ou refusé arrête l'exécution **avant** la création ou l'import
d'un runner, donc avant tout appel modèle. Aucune voie n'est qualifiée pour une campagne
aujourd'hui : la commande ci-dessous sort en `2` avec le motif natif de la matrice.

```bash
PYTHONPATH=experiments:. python3 experiments/scripts/run_experiment.py \
  --arm baseline --agent claude --repo django/django --seed 0 --adapter swebench \
  --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" --results-root "$RESULTS" \
  --runner te_harness.swebench:make_runner
```

**`development` — explicite.** `--development` exerce une combinaison non qualifiée, y compris un
runner historique choisi exprès. L'avertissement précède l'exécution : la voie, le code et le
motif de la matrice, et le fait que l'essai n'est pas une qualification Docker. Aucun repli sur
l'hôte, aucune substitution de runner. Les résultats vont sous `<bras>--development`, chaque ligne
porte `qualification: "development"`, et `aggregate.py` les tient hors de l'index officiel
(`--include-development` les écrit à part, marqués).

```bash
PYTHONPATH=experiments:. python3 experiments/scripts/run_experiment.py \
  --arm baseline --agent claude --repo django/django --seed 0 --adapter swebench \
  --tasks-file "$TOKENECONOMIZER_SWEBENCH_TASKS" --results-root "$RESULTS" \
  --runner te_harness.swebench:make_runner --development
```

Un lancement complet prend le même mode (`MODE=campaign` par défaut, `MODE=development` pour
l'essai) et le décide une seule fois, dans `experiments/scripts/launch/_env.sh` ; `DRYRUN=1`
affiche les deux verdicts sans autoriser de campagne. Le balayage
ci-dessous est un essai de développement, jamais une mesure publiable :

```bash
AGENT=claude MODEL=claude-sonnet-5 DOMAIN=swebench ARMS=baseline REPOS=django/django \
  SEEDS=0 LIMIT=1 DETACH=0 RUNNER=te_harness.swebench:make_runner \
  MODE=development bash experiments/scripts/launch/main_sweep.sh
```

`--development` ne convertit que les refus « non qualifié » (`unqualified-lane`, `smoke-only`,
`no-campaign`). Un runner synthétique, une voie absente de la matrice, une voie ambiguë, une
attestation manquante ou des versions qui ont bougé restent refusés dans les deux modes.

## Référence de la campagne

Décision du **10 décembre 2026** (#136) : le workload principal est **la liste TE courante de 277
tâches**, dans l'ordre exact des tableaux `groups` de
[`experiments/workloads/swebench.json`](../../experiments/workloads/swebench.json). Six dépôts sont
conservés — Django 40, Matplotlib 34, scikit-learn 60, Sphinx 44, SymPy 60, xarray 39, soit 277 — et
quatre bras, dans l'orthographe et l'ordre du manifeste : `baseline`, `inject-only`,
`code-memory-only`, `code-memory-microskills`. Seeds 0/1/2. Le plan complet représente 3 324 cellules
tâche/bras/seed et 72 [Benchmark Series](../../GLOSSARY.md) (une par dépôt, bras et seed), avant
tentatives supplémentaires et relances ; **ces nombres ne sont pas un budget**. Aucun retrait ni
réordonnancement silencieux : l'état natif est neuf par exécution, dépôt, bras et seed, persiste
entre les tâches, et le code repart du `base_commit` de chaque tâche sans accumuler les patches.

**SWE-Bench-CL est une comparaison documentaire secondaire** : 232 tâches, intersection de 170 avec
le corpus principal, sans remplacer ni réordonner les 277. La campagne principale se décrit comme
une campagne sur le workload TE, jamais comme une reproduction du curriculum CL officiel.

Le manifeste fait foi pour les faits — liste, ordre, empreintes, versions, sources :
`docs/benchmark/te-workload-136/manifest.json`, avec
[`te-workload-136/README.md`](te-workload-136/README.md) pour la décision et
[`swebench-cl-136/README.md`](swebench-cl-136/README.md) pour l'inventaire documentaire. Cette page
ne recalcule ni les comptes ni les empreintes. Le profil de grading dérivé a son propre manifeste,
[`te-workload-136/manifest-derived-v1.json`](te-workload-136/manifest-derived-v1.json) : celui des
277 tâches n'est pas modifié, et le dérivé porte une empreinte de sélection distincte, reliée à
celle de l'original.

## Ordre de progression

| Étape | Tickets existants | Critère de passage | État | Bloqueur |
| --- | --- | --- | --- | --- |
| 1. Qualification TE/Vibe | #136 ; PR #150 en brouillon | **Critère de #151, verbatim** : Résoudre la provenance/cohérence du grading officiel avec contrôles négatif/positif corrects ; compléter quatre bras, persistance/reprise et plusieurs cycles natifs suivis de tâches ultérieures. Aucun contournement par exclusion silencieuse ou listes de tests inventées. *Acquis à ce jour, sans changer le critère* : la **provenance** du grading est établie hors ligne — listes officielles intactes, leur contrôle reproduit toujours l'anomalie, et un **profil dérivé** explicite corrige la seule instance (régression dans `FAIL_TO_PASS`, test déjà passant dans `PASS_TO_PASS`), lié avant tout conteneur par un manifeste à empreinte de sélection neuve, reliée à celle de l'original, avec `resolved=false` sans correctif et `resolved=true` avec le patch de référence ([page](te-workload-136/README.md)). *Restent ouverts* : la cohérence du grading **officiel** — son contrôle reproduit l'anomalie, donc le critère n'est pas atteint —, les quatre bras au-delà de la baseline observée, la persistance/reprise et plusieurs cycles natifs suivis de tâches ultérieures. | bloqué | L'exécution elle-même : aucun des quatre bras au-delà de la baseline observée, ni cadence, ni persistance, ni reprise sur TE. Le grading **officiel** reste refusé sur `django__django-7530` ([preuves](te-workload-136/README.md)) |
| 1 bis. Mesure réelle de référence | Volet #121, campagne #133 à découper explicitement | Après qualification et validation du plan d'exécution, des critères d'analyse et du budget, commencer par le dépôt pilote complet, quatre bras et seed 0. Aucun changement de digest/prompt. Publier mesures et traces avant sélection des variantes. #131 ne bloque pas cette référence : sa dépendance concerne les choix expérimentaux ultérieurs. | bloqué | Étape 1, puis un [plan d'exécution chiffré](campaign-plan-151/README.md) et un budget validés |
| 2. Rejeux hors ligne | #130 et #49 | Rapports à entrées identiques sur traces représentatives attestées ; A–I et budgets de commentaires comparés séparément, sans appel modèle. Le rejeu A–G existe sur une **fixture déclarée** de cinq cycles, dont un fait déborder la fenêtre de huit sessions ; sur le corpus attesté il ne peut que nommer une absence — **28 transcriptions sur 28** manquantes dans un checkout propre — donc aucun chiffre A–G sur traces réelles et aucune variante recommandée. Ce qui est publié est cette absence nommée et un besoin de collecte chiffré. Les traces scriptées prouvent le fonctionnement technique, pas un comportement représentatif de Vibe. | ouvert | Aucun ticket bloquant ; exige des traces représentatives attestées — le corpus du 6 décembre est un diagnostic mono-fichier dont les traces sont hors git (#129 AC4) |
| 3. Arbitrage | #131 | Variantes retenues ou aucune, digest et contrôle de référence désignés, budgets chiffrés et décision consignée. | bloqué | #130 |
| 4. Générations réelles | #132 | Deux rapports séparés, sélection puis prompt à digest constant, modèle/entrées/cadence appariés, juge externe unique à l'aveugle. | bloqué | #130, et #131 pour les variantes retenues |
| 5. Extension et comparaisons de campagne | #133, volet #121 | Compléter la référence et les comparaisons retenues selon les budgets validés ; quatre bras/seeds sur TE ; tous les résultats et coûts publiés. Les variantes attendent #131 et les preuves pertinentes de #132. Si l'existant est retenu, aucune génération expérimentale n'est requise pour poursuivre sa référence. | bloqué | #136, puis budget validé |
| 6. Stock chaud v2 | #124, volet #120 | Sessions de préparation et coupure sans fuite figées ; stock natif inventorié, valide, gelé et identifiable par empreinte. | ouvert | Une exécution réelle attend #136 et un budget ; la préparation hors ligne n'en dépend pas |
| 7. Réutilisation contrôlée | #126 et #125 | Paires valides avec injections attestées ; effet de l'injection séparé de celui de la consigne ; résultats tâche/seed et comptabilité complète. #126 attend #124 ; #125 exige son propre stock gelé attesté. | bloqué | #124 pour #126 ; pour #125, son propre stock gelé attesté et #136 |
| 8. Bilan | #127 et synthèse de cette issue | Ledger réconcilié, amortissement et limites publiés ; liens vers rapports de qualification, proposeur, campagne principale et stock chaud ; décisions produit distinctes. | ouvert | Le ledger n'est pas réconcilié (voir « Budget ») et les étapes 1 à 7 ne sont pas closes |

Cet ordre organise les priorités, sans imposer un graphe strict de huit dépendances : préparation et
expériences à stock chaud peuvent avancer après #136, leur qualification et leur accord de budget. Ne
pas bloquer ces travaux sur #133 par simple position dans le tableau.

## Décisions

Les dates sont celles que portent les décisions. Celles des deux tours de revue sont celles de la
publication de #151, le 10 décembre 2026 ; le corps de #151 nomme les décisions confirmées par le
mainteneur.

| Date | Décision | Ticket | Source |
| --- | --- | --- | --- |
| 8 décembre 2026 | La référence de rentabilité est SWE-Bench-CL. **Remplacée le 10 décembre.** | #136 | [corps de #136](https://github.com/maurice30120/TokenEconomizer/issues/136) ; remplacement consigné dans [`swebench-cl-136/README.md`](swebench-cl-136/README.md) |
| 8 décembre 2026 | Priorité Docker : plus aucune nouvelle exécution de tests ou de benchmarks Vibe avant le raccordement de la voie dans Docker (#137). Les audits documentaires restent possibles. | #137 | [corps de #121](https://github.com/maurice30120/TokenEconomizer/issues/121) ; [`qualification-137/validation.md`](qualification-137/validation.md) |
| 8 décembre 2026 | Calculator reste un corpus historique de smoke/diagnostic ; la campagne de rentabilité utilise le workload qualifié par #136. | #136 | [corps de #121](https://github.com/maurice30120/TokenEconomizer/issues/121) |
| 8 décembre 2026 | Les indicateurs de saturation du digest (#111) entrent dans chaque rapport de benchmark, y compris favorable. | #136 | [corps de #136](https://github.com/maurice30120/TokenEconomizer/issues/136) |
| 9 décembre 2026 | Cadences distinctes : produit à 3 conversations terminées, référence benchmark à 5 tâches pour les trois bras apprenants, baseline sans proposeur ; remplace l'harmonisation à cinq sessions partout. | #137 | [ADR-0006](../adr/0006-product-and-benchmark-proposer-cadences.md), accepté le 9 décembre 2026 |
| 9 décembre 2026 | Benchmark Workspaces attestés : état, exports et reprise nommés explicitement, jamais déduits d'un chemin. | #137 | [ADR-0005](../adr/0005-attested-benchmark-workspaces.md) |
| 10 décembre 2026 | Workload principal : 277 tâches TE dans leur ordre exact, six dépôts, quatre bras, seeds 0/1/2 ; CL devient une comparaison documentaire secondaire (232 tâches, intersection de 170). | #136 | [`te-workload-136/README.md`](te-workload-136/README.md) et `docs/benchmark/te-workload-136/manifest.json` |
| 10 décembre 2026 | Référence sur l'existant avant toute optimisation : après qualification et accord de budget, mesurer digest et prompt inchangés avant de sélectionner des variantes. | #151 | [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) |
| 10 décembre 2026 | Critère de succès : qualité de résolution préservée d'abord, puis travail évité démontré ; rentabilité évaluée séparément. Une baisse des lectures seule ne suffit pas. | #151 | [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) |
| 10 décembre 2026 | Deux contrastes principaux : `code-memory-only` contre `baseline`, et `code-memory-microskills` contre `inject-only` ; le combiné contre `baseline` mesure l'effet total, sans l'attribuer automatiquement au Code Memory. | #151 | [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) |
| 10 décembre 2026 | Périmètre du pilote : un dépôt complet, quatre bras, seed 0, dépôt et ordre choisis avant les résultats. Le pilote qualifie la consommation et le fonctionnement réels, avec des conclusions locales. | #151 | [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) |
| 10 décembre 2026 | Analyse prédéfinie : marge de dégradation acceptable, gain de travail évité recherché et méthode d'analyse figés avant les appels réels ; trois catégories de conclusion — bénéfice démontré, résultat défavorable, preuve insuffisante. | #151 | [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) |
| 10 décembre 2026 | Blocage des conclusions de résolution tant que le faux succès du grader persiste ; les 277 tâches restent la référence, et tout changement de métadonnées ou de corpus exige un arbitrage documenté et un nouveau manifeste. | #136, #151 | [`te-workload-136/README.md`](te-workload-136/README.md) ; [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) |
| 10 décembre 2026 | Correction des métadonnées de grading : les listes officielles restent la référence et reproduisent l'anomalie ; une seule instance (`django__django-7530`) reçoit un profil **dérivé** explicite. Ni les 277 tâches, ni l'ordre, ni les seeds, ni les quatre bras, ni le score officiel ne changent ; un résultat dérivé n'est jamais un score SWE-bench officiel (`official_comparable_score: false`). | #136, #151 | [ADR-0007](../adr/0007-derived-grading-profile-for-one-instance.md), arbitré le 10 décembre 2026 ; [`manifest-derived-v1.json`](te-workload-136/manifest-derived-v1.json) |
| 10 décembre 2026 | Crédits et budget : Vibe est l'agent retenu ; les crédits disponibles ne chiffrent pas le budget et les plafonds existants sont conservés, dont les 50 USD du volet stock chaud. Modèle, périmètre, estimation, plafond et règle d'arrêt sont consignés avant tout appel réel. | #107, #151 | [spec #151](https://github.com/maurice30120/TokenEconomizer/issues/151) ; règle du ledger en [user story 14 de #107](https://github.com/maurice30120/TokenEconomizer/issues/107) |

## État et prochaine action utile

**Terminé.** #128 (audit du port Vibe), #129 (attestation du corpus historique) et #137 (socle
Docker natif) sont fermés ; les tickets de la voie Docker (#140, #141, #142, #143, #144, #146)
sont fermés avec elle. Leur clôture ne qualifie pas le workload TE complet et ne doit pas être lue
comme telle.

**Bloqué.** #133 et #126 par #136 ; #132 et #131 par #130. La PR #150 est en brouillon et son
provider scripté n'établit aucun résultat de résolution modèle.

**Mesuré hors ligne.** Un audit a parcouru les 277 tâches TE, hors Docker et hors réseau, avec les
deux exports épinglés : **251 `coherent`**, **16 `metadata_inconsistent`**, **10
`insufficient_evidence`** ([Calibration](te-workload-136/README.md#calibration)). Il établit, ligne
par ligne, si les listes scorées peuvent exprimer le test que le `test_patch` modifie, et il nomme
les lignes où la donnée manque au lieu de les compter comme cohérentes. Il n'exécute aucun test de
tâche, ne qualifie aucun bras, et ne modifie aucune liste, aucun ordre, aucun JSON. La mesure a fait
démoter un invariant de gate à signal — `unscored_test_patch_test`, pour la seule forme où le
`test_patch` se contente d'**ajouter** un test voisin ; les deux formes restent mesurées et
publiées.

**Verdicts nommés.** Le contrôle négatif/positif ne rend plus un booléen nu : il nomme un verdict,
et ce verdict dit **quel profil** il a jugé
([`grading_control.py`](../../experiments/te_harness/grading_control.py)). `controlled` sur le
profil dérivé, `metadata_inconsistent` sur le profil officiel ; `positive_control_failed` et
`harness_failed` sont les deux autres issues. **Cette branche n'a relancé aucune voie
conteneur** : les contrôles dérivés sans-agent ont été exécutés le **10 décembre 2026** et leurs
preuves sont publiées
([`grading-control-derived-v1.json`](te-workload-136/grading-control-derived-v1.json), deux
contrôles de tâche, zéro tâche d'agent). Les verdicts nommés, eux, sont rendus sur les
rapports déjà publiés, et la clé `verdict` n'est donc pas encore écrite dans un `control.json`
publié.

**Ouvert.** Les volets #121, #122 et #120 ; #124, #125, #127 et #130 ; #136 comme prérequis. Pi
reste différé : #123, #134, #135, #145, #147. #138 est une exploration séparée, non bloquante,
soumise à arbitrage.

**Prochaine action libre : compléter la qualification d'exécution sur TE (#136), sous Docker, avec
un provider scripté et sans appel payant** — les quatre bras natifs, la persistance/reprise entre
les tâches et plusieurs cycles natifs suivis de tâches ultérieures. **La provenance du grading est
établie ; la cohérence du grading officiel reste ouverte** : `qualification.json` →
`remaining[0]` la nomme toujours parmi ce qui manque avant toute campagne
([`qualification.json`](te-workload-136/qualification.json)), et seuls deux profils hors ligne,
qui ne qualifient rien, la traitent aussi loin qu'elle peut l'être.

## Rapports

Une ligne par page ; les fichiers de données d'un paquet sont nommés dans sa ligne. Chaque fait a
un seul propriétaire : la colonne « Ce qu'elle prouve » nomme le fichier qui le porte, et les deux
dernières colonnes se lisent ensemble.

| Page | Ce qu'elle prouve | Ce qu'elle ne prouve pas |
| --- | --- | --- |
| [`te-workload-136/README.md`](te-workload-136/README.md), avec [`manifest.json`](te-workload-136/manifest.json), [`provenance.json`](te-workload-136/provenance.json), [`manifest-derived-v1.json`](te-workload-136/manifest-derived-v1.json), [`grading-control.json`](te-workload-136/grading-control.json), [`grading-control-derived-v1.json`](te-workload-136/grading-control-derived-v1.json), [`qualification.json`](te-workload-136/qualification.json), [`grader-preflight.json`](te-workload-136/grader-preflight.json) et [`native-probe.json`](te-workload-136/native-probe.json) | La décision du 10 décembre : 277 tâches figées, ordre, sources et empreintes ; les deux profils de grading — l'officiel, dont le contrôle reproduit l'anomalie sur `django__django-7530`, et le dérivé, lié par son manifeste et dont les contrôles sans-agent passent (`resolved=false` sans correctif, `resolved=true` avec le patch de référence) ; la calibration de l'audit sur les 277 ; le verdict nommé de chaque contrôle ; une conversation native baseline sous Docker | La qualification d'exécution (`execution_qualified: false`) ; un second bras ; une cadence, une persistance et une reprise sur TE ; un coût fournisseur. Le profil dérivé n'est comparable à aucun score officiel |
| [`swebench-cl-136/README.md`](swebench-cl-136/README.md) | L'inventaire documentaire et le remplacement du scénario CL par les 277 tâches TE, avec les six dépôts et leurs nombres. **Son titre se lit à l'envers** : le corps dit TE principal, CL secondaire | Aucune exécution : aucun test ni benchmark n'y a été lancé, et sa partie antérieure au 10 décembre précède la qualification |
| [`swebench-cl-136/candidate-manifest.json`](swebench-cl-136/candidate-manifest.json) | Le manifeste candidat du workload TE (`status: candidate_not_execution_authorized`), épinglé à `te-workload-136/manifest.json` par un test | Ni un gel ni une qualification : le gel est dans `te-workload-136/manifest.json` |
| [`swebench-cl-136/cl-selection-report.md`](swebench-cl-136/cl-selection-report.md) et [`cl-candidate-manifest.json`](swebench-cl-136/cl-candidate-manifest.json) | L'analyse CL secondaire : 232 tâches, leur ordre officiel, l'intersection de 170 | Un corpus principal, ni la qualification des transitions dans l'ordre TE |
| [`swebench-cl-136/selection-inventory.json`](swebench-cl-136/selection-inventory.json) et [`base-stability-audit.json`](swebench-cl-136/base-stability-audit.json) | L'inventaire des six dépôts et l'audit de stabilité des transitions **dans l'ordre CL** | Une stabilité dans l'ordre TE, ni un appariement des cellules historiques |
| [`swebench-cl-source-notes.md`](swebench-cl-source-notes.md) | L'audit des sources primaires épinglées : dépôt, révision, version, nombre de séquences et de tâches | Une sélection, ni une exécution : c'est une note de provenance |
| [`qualification-137/report.md`](qualification-137/report.md) et [`manifest.json`](qualification-137/manifest.json) | La matrice des voies de benchmark : douze lanes, quatre qualifiées pour un run, zéro pour une campagne ; chaque ligne dit ce qu'elle n'atteste pas | Le workload #136, la parité complète, le budget et les voies multi-conversations. **Page générée** depuis `experiments/qualification.json` : on édite la ligne, pas la page |
| [`parity-156/README.md`](parity-156/README.md) | La parité #156 : sélection et admission, contrat livré, prompts, coûts, les trois cas de non-livraison — absence légitime, canal muet, coût inconnu — et le cycle natif (`fold_session` + `hook.run`) comparé sur la même transcription, la même réponse de proposeur et le même appel ; chaque ligne nomme le test qui l'établit | Ce qui ne peut pas être comparé, dit dans la page : l'id stocké (uuid4 par admission), la cadence comme nombre (sessions contre tâches, divergence assumée par l'ADR-0006), le compteur de tentatives côté plugin, et le transport. Aucun changement produit, aucun appel payant |
| [`qualification-137/validation.md`](qualification-137/validation.md) | Le rejeu du 10 décembre : suite hors ligne dans un conteneur en lecture seule et sans réseau (3 431 réussis, 52 ignorés) | Un grading officiel, ni le budget |
| [`swebench-cl-sequence.md`](swebench-cl-sequence.md) | Une série native sur sept instances `psf/requests`, chacune dans son image officielle, état persistant entre les tâches | Le workload de valeur : sept tâches donnent **un** cycle de proposeur, et la page ne fige pas les 277 |
| [`swebench-native-qualification.md`](swebench-native-qualification.md) | Le raccordement de la voie native sur une tâche SWE-Bench (`psf__requests-2317`), provider scripté, `resolved: false` | Une résolution modèle, ni une tâche des 277 : la preuve Vibe générique n'est pas une preuve SWE-Bench |
| [`refusals-113/README.md`](refusals-113/README.md), avec [`debrief.md`](refusals-113/debrief.md), [`quality.json`](refusals-113/quality.json), [`build_debrief.py`](refusals-113/build_debrief.py), `refusals-113/stock-seed0.json`, `refusals-113/refusals.jsonl`, `refusals-113/refusals-run1.jsonl`, `refusals-113/run1-truncated/`, `refusals-113/s1/` et `refusals-113/s2/` | Le diagnostic des refus de Code Memory sur les seeds 1 et 2, rejouable hors ligne, et le dernier total de ledger publié | Que la dépense Vibe du 6 décembre soit comprise dans ce total : la réconciliation n'est pas faite |
| [`vibe-20261206/README.md`](vibe-20261206/README.md) et [`manifest.json`](vibe-20261206/manifest.json) | La provenance des deux runs Vibe du 6 décembre 2026 : un chemin relatif, un `sha256` et un nombre d'octets par ligne et par tentative | Le contenu des traces (hors git par conception), ni la valeur du Code Memory : corpus de diagnostic mono-fichier |
| [`vibe-20261206-reconciliation.md`](vibe-20261206-reconciliation.md) | La réconciliation des compteurs aux dollars publiés, Valid Series et Total Known Spend tenus séparés | Un gain de Code Memory : le gate d'apprentissage n'a pas été atteint, et le corpus n'est pas représentatif |
| [`vibe-code-memory-retrospective-2026-12-07.md`](vibe-code-memory-retrospective-2026-12-07.md) | L'observation du 7 décembre : dans les trois paires où des cartes ont été livrées, les deux bras ont lu les mêmes fichiers parce que les prompts les imposaient | Un effet des cartes, ni une mesure de rentabilité |
| [`code-memory-cut-proposal-2026-12-08.md`](code-memory-cut-proposal-2026-12-08.md) | Une proposition de coupure 1-16 / 17-20 avec son garde anti-fuite. **Page gelée, arbitrage en cours** ; sa ligne « ticket #114 bloqué » précède la fermeture de #114 | Une décision : la confirmation du mainteneur est encore en attente |
| [`swe-bench-second-milestone.md`](swe-bench-second-milestone.md) | Le cadrage historique de SWE-Bench comme second workload (#81, sous #29 et #76). **Page gelée, décision en attente** | Le workload TE : la page ne mentionne pas les 277 tâches et précède la décision du 10 décembre |
| [`django-122/README.md`](django-122/README.md), avec [`report.json`](django-122/report.json) | Dix tâches Vibe, huit propositions, six admissions sur des tests, aucune livraison | Index purgés et digests intermédiaires absents. Origine de la concentration indéterminée |
| [`digest-variants-130/README.md`](digest-variants-130/README.md), avec [`report.json`](digest-variants-130/report.json) | La comparaison A–G à entrées identiques — fenêtre, plafond et cinq cycles — sur une **fixture déclarée**, écrite pour l'occasion ; le garde de refus mesuré cycle par cycle ; **ce qu'un débordement de la fenêtre de huit sessions dépose et laisse** ; et l'absence nommée du corpus attesté : **28 transcriptions sur 28** manquantes dans un checkout propre, donc aucun chiffre A–G sur traces réelles et aucune variante recommandée | Rien sur du code réel : la fixture ne représente aucun dépôt, un seul débordement ne fait pas une politique de fenêtre, aucun dollar par variante n'existe, et adopter une variante est #131. Rejeu publié dans un conteneur épinglé — image construite avec le réseau, rejouée sous `--network none` — et attesté par le document lui-même : son bloc `environment` est projeté du marqueur de conteneur, de l'interpréteur et de la table de routage que le processus de publication a observés de son propre run, et c'est la page qui en donne les valeurs et l'ID de l'image, le run ne pouvant nommer ni l'une ni l'autre |
| [`vibe-toolprune-256/README.md`](vibe-toolprune-256/README.md) | La matrice #256 sur Vibe 3.2.7 : définitions directes, recherche et déclarations MCP, exécution, portée et restauration pour les outils intégrés, MCP et plugins ; 40 invocations, toutes les restaurations conformes | Un retrait général des définitions intégrées, l’exposition directe des plugins, les autres versions ou modes, ni une économie de tokens ou de coût |
| [`campaign-plan-151/README.md`](campaign-plan-151/README.md) | Le plan préalable à toute exécution réelle : les valeurs à figer (celles que la section suivante liste) et le contrôleur qui rend un verdict nommé ; son statut exact est dans la page | Rien d'exécuté : un plan ne mesure pas, et il n'autorise aucune dépense à lui seul |

Hors du répertoire, quatre références de cadre : [`../../GLOSSARY.md`](../../GLOSSARY.md),
[ADR-0005](../adr/0005-attested-benchmark-workspaces.md),
[ADR-0006](../adr/0006-product-and-benchmark-proposer-cadences.md) et
[ADR-0007](../adr/0007-derived-grading-profile-for-one-instance.md). Le run book et les
commandes de lancement sont dans [`../../experiments/README.md`](../../experiments/README.md), qui
décrit aussi le contrôle historique Web-Bench : celui-ci reste un contrôle de port, pas une mesure
de valeur.

## Budget

Le plafond de **50 USD** est conservé (#107, user story 14 ; #151 ne le remplace pas). Le dernier
total publié est **2,4422 USD au 8 décembre 2026**
([`docs/benchmark/refusals-113/README.md`](refusals-113/README.md), ligne 35). Il **n'est pas réconcilié** avec la
dépense Vibe du 6 décembre 2026 — 0,963268988 USD publiés dans
[`vibe-20261206-reconciliation.md`](vibe-20261206-reconciliation.md) — et le critère d'acceptation
de #127 (« la dépense totale de la campagne est réconciliée avec le ledger, sous les 50 USD ») reste
ouvert.

Une **dépense du 17 décembre 2026** s'ajoute, elle non plus non réconciliée : les deux A/B de #132 —
prompt de création et seuil du proposeur — ont coûté **≈ 0,15 USD**, soit 24 appels de
`deepseek-v4-1-flash-1017` par `sidecall.vibe_call`, 504 777 tokens effectifs au tarif de référence
de 0,3 USD par million d'entrées, sur les digests enregistrés d'ExpressJS `s0` et `s1`, de React `s0`
et de Table `s0` (rapport et limites en commentaire de #132). Le total de 2,4422 USD ci-dessus date
du 8 décembre et ne l'inclut pas : la page le nomme, elle ne le fond pas dans un chiffre qu'elle ne
peut pas vérifier.

Aucun fichier de ledger n'existe dans le dépôt : le total vit en prose dans deux pages et dans un
champ de `refusals-113/quality.json`, et `build_debrief.py` y réinjecte un antérieur de 2,3322 USD.
Cette page ne crée pas d'artefact de ledger pour combler l'écart ; elle constate l'écart.

## Ce que ce cadre ne conclut pas

- **Sélection figée ≠ exécution qualifiée.** Le gel porte sur la liste, l'ordre et les empreintes ;
  il ne qualifie ni un bras au-delà de la baseline observée, ni une cadence, ni une reprise.
- **229 tâches de provenance ≠ 277 tâches courantes.** La provenance historique de 229 tâches ne
  prouve pas que les 277 tâches actuelles aient été exécutées ; leurs résultats restent séparés tant
  que l'appariement n'est pas établi.
- **Le faux succès concerne une instance et les snapshots observés.** Il ne s'étend ni aux 276
  autres tâches, ni aux anciennes cellules, sans vérification.
- **Un profil dérivé n'est pas une exécution qualifiée.** Corriger les deux listes scorées d'une
  seule instance, avec un manifeste lié et des contrôles sans-agent verts, ne qualifie ni un bras,
  ni une cadence, ni une reprise, et ne rend aucun score comparable à l'officiel.
- Aucun coût fournisseur n'est déduit d'un provider scripté, et aucune preuve insuffisante ne vaut
  preuve d'absence de régression.

## Livrable préalable à toute exécution réelle

Le préalable est un plan chiffré, [`docs/benchmark/campaign-plan-151/README.md`](campaign-plan-151/README.md).
Il doit désigner : le dépôt pilote ; le fournisseur et le modèle effectifs, leurs versions ; les
paramètres de génération et de tentative ; les seuils et la méthode d'analyse ; le plafond de
consommation ; les conditions d'arrêt et de reprise. Ces valeurs sont déterminées et validées à cette
étape, jamais supposées ici. La publication de cette page n'autorise aucun appel modèle payant.
