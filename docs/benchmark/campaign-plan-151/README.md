# Plan préalable à toute exécution réelle — squelette et contrôleur (#151)

> **Reprise du 11 décembre 2026.** #151 est archivée. Le branchement de ce contrôleur et
> l'extension du plan (estimation et périmètre détaillé) restent suivis dans
> [#157](https://github.com/maurice30120/TokenEconomizer/issues/157) ; les valeurs et l'accord
> humain du pilote appartiennent à [#160](https://github.com/maurice30120/TokenEconomizer/issues/160).
> Un verdict `approved` vérifie les règles présentes dans ce module ; il ne remplace ni
> l'accord humain ni les gates de campagne des specs actives.
>
> **Reprise du raccordement (#155).** Ce paquet décrit la campagne, pas la mesure : le
> benchmark comparatif suit désormais le harnais historique sans plugin
> ([#154](https://github.com/maurice30120/TokenEconomizer/issues/154)) — quatre bras sur
> `experiments/scripts/run_experiment.py` + `te_bench/facade.py` +
> `te_bench/code_memory_stage.py`, **une conversation par tâche, sans retry**, le protocole étant
> porté par `te_bench/comparative.py` et attesté par la trace de la tâche. Il se **sélectionne**
> (`--benchmark-protocol historical-no-plugin`, ou `BENCHMARK_PROTOCOL` pour le lancement) : le
> nom d'un bras ne suffit pas, et les cellules warm-stock et appariées restent inchangées.
> Aucune lane n'est qualifiée pour ce protocole aujourd'hui (les lignes
> `historical-no-plugin` de `experiments/qualification.json`, hôte et conteneur, sont
> déclarées, non qualifiées, `campaign: false`) : un lancement est refusé, et ce paquet
> n'ouvre aucune campagne.
> Aucun second benchmark comparatif n'est maintenu : les scénarios chiffrés ci-dessous restent des
> valeurs historiques datées, pas une autorisation de campagne. Reprise : lire les critères de
> [#157](https://github.com/maurice30120/TokenEconomizer/issues/157) (lancement) et
> [#160](https://github.com/maurice30120/TokenEconomizer/issues/160) (valeurs, accord humain),
> puis remplir [plan.json](plan.json) ; ne pas reprendre l'ancienne liste de prochaines étapes
> du handoff de la PR #162, qui précède la réorganisation du 11 décembre 2026.

Statut : **squelette commité, aucune valeur décidée.** Ce paquet ne contient ni fournisseur, ni
modèle, ni dépôt pilote, ni seuil : les valeurs sont à déterminer par le mainteneur, et
la spec ne les fournit pas. **Aucun appel modèle payant n'est autorisé par ce paquet.**

Le [plan](plan.json) est le document à remplir et à valider avant la première exécution réelle.
Le contrôleur `te_harness.campaign_plan` le lit et rend un verdict nommé.
**Les trois points d'entrée consultent ce plan depuis #157** : le driver, les lanceurs et le
planificateur l'appellent avant la première cellule (voir [Raccordement](#raccordement--fait-par-157)).

## Pourquoi ce paquet existe

**La justification tient dans une phrase de #151** — le paragraphe « Livrable préalable à toute
exécution réelle » de ses *Further Notes*, que [le point de pilotage](../README.md#livrable-préalable-à-toute-exécution-réelle)
reprend mot pour mot : « *Livrable préalable à toute exécution réelle : un plan chiffré désignant
le dépôt pilote, le fournisseur et le modèle effectifs, leurs versions, les paramètres de génération
et de tentative, les seuils et la méthode d'analyse, le plafond de consommation et les conditions
d'arrêt/reprise.* » La même phrase ajoute que « *ces valeurs seront déterminées et validées à cette
étape* » et que « *la publication de la spec n'autorise aucun appel modèle payant* ».

Ce paquet n'ajoute donc **ni moteur ni protocole** : il rend vérifiable un livrable que la spec
nomme elle-même, là où #151 interdit d'inventer autre chose (« *Aucun nouveau moteur ni
infrastructure de test propre à cette issue de coordination* »). Une phrase de spécification
n'empêche rien ; `te_harness/campaign_plan.py` la transforme en verdict nommé. Il lit un document
et répond à une seule question — **l'exécution que ce document décrit peut-elle dépenser de
l'argent ?** Aucune valeur n'est devinée : un champ vide reste vide, et un plan incomplet
**n'autorise rien**. Ses tests vivent avec les autres, dans
[`experiments/tests/test_campaign_plan.py`](../../../experiments/tests/test_campaign_plan.py), et il
n'ouvre ni réseau, ni Docker, ni horloge.

## Le contrôleur

```bash
PYTHONPATH=experiments:. python -m te_harness.campaign_plan docs/benchmark/campaign-plan-151/plan.json
```

Sans argument, il lit le squelette commité (`docs/benchmark/campaign-plan-151/plan.json`).

| code de sortie | sens |
|---|---|
| `0` | `approved` — le plan est complet, cohérent, gelé, et autorise l'exécution qu'il décrit, dans son plafond |
| `1` | `incomplete`, `inconsistent` ou `refused` — ce plan n'autorise rien |
| `2` | le document n'est pas un plan : fichier illisible, JSON invalide, pas un objet, `schema` inconnu |

Le contrôleur n'importe que la bibliothèque standard, n'ouvre aucune socket, ne lit ni le ledger
ni le dépôt, et ne demande jamais l'heure : les seuls instants qu'il compare sont les deux que le
document fournit (`analysis.frozen_at`, `observations.first_at`). Un contrôle qui interrogerait
l'horloge ne pourrait pas rejouer le verdict du mois dernier.

Il ne lance rien, n'écrit rien, et ne juge pas la valeur d'un champ : il vérifie qu'elle est là
et que le document ne se contredit pas. Choisir `50` ou `500` dollars, `0,02` ou `0,05` de marge,
reste une décision du mainteneur.

## Les quatre verdicts

| verdict | ce qu'il veut dire | autorise un appel payant |
|---|---|---|
| `approved` | tous les champs requis sont remplis, toutes les règles tiennent | **oui**, dans le plafond du plan |
| `incomplete` | un champ requis est absent, nul, vide, ou tient encore un marqueur de brouillon | non — n'autorise rien |
| `inconsistent` | le document se contredit : un seuil sans méthode d'analyse | non — n'autorise rien |
| `refused` | le document porte une prétention sur laquelle la campagne ne peut pas partir : plafond absent ou nul, aucun contrôle de référence, reprise non nommée, seuil enregistré après des observations, date de gel illisible | non — n'autorise rien |

L'ordre de priorité est `refused` > `inconsistent` > `incomplete`. Un refus n'est jamais
requalifié en « simple manque » parce qu'un autre champ manque aussi : combler les autres champs
ne rendrait pas le document dépensable, et un lecteur doit corriger le refus d'abord. Les
justifications de tous les verdicts sont imprimées ensemble, avec le chemin du champ fautif.

Un marqueur de brouillon est un mot d'une liste fermée (`TBD`, `TODO`, `FIXME`, `placeholder`,
`à déterminer`, `n/a`, …) ou un gabarit (`<…>`, `${…}`, `{{…}}`). Un champ qui vaut `0` n'est pas
vide : c'est une affirmation, et c'est la règle du plafond qui la refuse.

`_status` est la déclaration de son auteur (`incomplete` sur le squelette, `approved` une fois le
plan validé). Le contrôleur l'exige — un plan doit dire où il en est — et ne s'y fie jamais : un
`approved` écrit dans le fichier n'autorise rien, et un plan complet qui se déclare `incomplete`
est approuvé sur son contenu. Le verdict fait foi, pas la signature.

## Les champs requis

Chaque ligne est une entrée de la table `FIELDS` du module : le champ, ce qu'il désigne, **la
phrase de #151 dont il vient**, pourquoi il doit être figé **avant le premier appel réel**, et ce
que le contrôleur rend quand il manque. Un champ nul, vide ou resté en brouillon produit le code
indiqué, avec le verdict indiqué. **Une ligne sans phrase de #151 (ou de #157, pour l'estimation et le périmètre) en regard
n'a pas sa place ici** :
c'est la règle de ce paquet, et la raison pour laquelle il ne porte ni budget détaillé, ni
amortissement, ni plan de collecte — #151 les confie à #133, #107 et #130.

| champ | ce que c'est | source #151 | pourquoi le figer avant le premier appel | s'il manque |
|---|---|---|---|---|
| `_status` | l'état que le document se donne | « Ces valeurs seront déterminées et validées à cette étape » ; étape 1 bis : « un plan d'exécution chiffré et un budget validés » | qu'un lecteur sache si le plan est un brouillon ou une validation | `missing-_status`, `incomplete` |
| `pilot.repository` | le dépôt pilote complet, `owner/name` | « désignant le dépôt pilote » ; « commencer par le dépôt pilote complet » | c'est lui qui qualifie la consommation et le fonctionnement réels ; le choisir après les résultats revient à choisir un résultat | `missing-pilot-repository`, `incomplete` |
| `effective.provider` | le fournisseur qui répond réellement | « le fournisseur et le modèle effectifs » | un coût fournisseur ne se déduit pas d'un provider scripté ; le nom doit précéder la dépense | `missing-effective-provider`, `incomplete` |
| `effective.model` | le modèle effectif | « le fournisseur et le modèle effectifs » | deux modèles, deux campagnes : le nom ne se change pas en cours de route | `missing-effective-model`, `incomplete` |
| `versions.plugin` | la version du plugin TokenEconomizer, ou `absent` sur une voie qui n'en installe aucun (#154) | « leurs versions » ; Docker et traçabilité : « plugin, CLI, modèle, fournisseur, SHA, images … attestés » | une mesure vaut pour une version ; sans elle, aucune reprise n'est comparable | `missing-versions-plugin`, `incomplete` |
| `versions.cli` | la version de l'agent (CLI) | « leurs versions » ; Docker et traçabilité : « plugin, CLI, modèle, fournisseur, SHA, images … attestés » | même raison : l'agent est une variable de l'expérience, pas un décor | `missing-versions-cli`, `incomplete` |
| `versions.model` | la révision du modèle | « leurs versions » ; Docker et traçabilité : « plugin, CLI, modèle … attestés » | un identifiant de modèle n'est pas une révision ; la reprise compare des révisions | `missing-versions-model`, `incomplete` |
| `versions.provider_revision` | la révision côté fournisseur | « leurs versions » ; « le fournisseur peut servir un autre état sous le même nom » est la raison de la révision | le fournisseur peut servir un autre état sous le même nom | `missing-versions-provider_revision`, `incomplete` |
| `versions.image_digests` | les digests des images utilisées | Docker et traçabilité : « SHA, images … attestés » | un tag se déplace, un digest non : c'est ce qui rend l'image attestable | `missing-versions-image_digests`, `incomplete` |
| `parameters.generation` | les paramètres de génération (température, tokens, …) | « les paramètres de génération » | ce sont les conditions de comparaison entre bras | `missing-parameters-generation`, `incomplete` |
| `parameters.attempt` | les paramètres de tentative (nombre, règles de relance) | « […] et de tentative » ; « ne pas promettre un cycle aux tâches 5/10/15 » | une tentative de plus change le travail mesuré et le coût | `missing-parameters-attempt`, `incomplete` |
| `analysis.resolution_margin` | la marge de dégradation acceptable en résolution | Analyse prédéfinie : « la marge de dégradation acceptable en résolution » | #151 la veut fixée **avant** les appels réels ; décidée après, elle décrit les résultats au lieu de les juger | `missing-analysis-resolution_margin`, `incomplete` |
| `analysis.avoided_work_gain` | le gain de travail évité recherché | Analyse prédéfinie : « le gain de travail évité recherché » | même raison : c'est la seconde mesure de succès, pas une lecture d'après coup | `missing-analysis-avoided_work_gain`, `incomplete` |
| `analysis.method` | la méthode d'analyse (appariement, intervalle, juge à l'aveugle) | Analyse prédéfinie : « la méthode d'analyse » | un seuil sans méthode ne s'interprète pas, donc ne se fige pas | `missing-analysis-method`, `incomplete` |
| `analysis.frozen_at` | la date de gel des seuils et de la méthode, ISO 8601 | « puis les figer après validation » ; « Ne pas décider ces seuils après observation des résultats » | c'est la preuve que le gel précède les observations ; sans date, le gel n'est pas démontrable | `missing-analysis-frozen_at`, `incomplete` |
| `cap.amount_usd` | le plafond de consommation de cette exécution, en USD | « le plafond de consommation » ; hors périmètre : « Dépense illimitée au motif que des crédits Vibe sont disponibles » | #151 met la dépense illimitée hors périmètre ; un plafond absent n'est pas un plafond à zéro | `no-cap`, **`refused`** |
| `stop.conditions` | les conditions d'arrêt | Crédits : « consigner modèle, périmètre, estimation, plafond et règle d'arrêt » | un arrêt décidé en cours de route est une décision prise sur les résultats | `missing-stop-conditions`, `incomplete` |
| `resume.condition` | la condition de reprise, nommant les versions compatibles | Docker et traçabilité : « Reprise explicitement nommée et refusée en cas d'incompatibilité » | une reprise non nommée mélange deux exécutions indépendantes (ADR-0006) | `no-resume-condition`, **`refused`** |
| `reference_control.description` | ce que le contrôle de référence maintient constant | Référence avant optimisation : « mesurer l'existant, digest et prompt inchangés, avant de sélectionner des variantes » | #151 mesure l'existant, digest et prompt inchangés, avant toute variante | `no-reference-control`, **`refused`** |
| `reference_control.digest_unchanged` | le digest de référence est inchangé (`true`) | Référence avant optimisation : « digest et prompt inchangés » | si le digest bouge, on ne mesure plus la référence | `no-reference-control`, **`refused`** |
| `reference_control.prompt_unchanged` | le prompt de référence est inchangé (`true`) | Référence avant optimisation : « digest et prompt inchangés » | si le prompt bouge, la référence devient une variante | `no-reference-control`, **`refused`** |
| `estimate.task_runs` | le nombre de courses de tâche que l'exécution paie | #157 : « Exiger dans le plan une estimation de consommation et un périmètre exploitable » | un plafond dit ce que la dépense ne dépassera pas, jamais ce qu'elle coûte : sans estimation, rien ne se compare au plafond | `missing-estimate-task_runs`, `incomplete` |
| `estimate.usd` | la consommation estimée, en USD | #157 : « une estimation de consommation » | le chiffre que le plafond borne ; un plafond seul ne remplace pas une estimation | `missing-estimate-usd`, `incomplete` |
| `scope.arms` | les bras couverts, dans l'ordre figé | #157 : « quatre bras » ; #74 : les quatre bras de comparaison | un périmètre qui ne nomme pas les quatre bras, ou les nomme dans un autre ordre, décrit une autre mesure | `missing-scope-arms`, `incomplete` |
| `scope.seeds` | les seeds couverts | #157 : « seed 0 » | le pilote est le premier seed ; trois seeds, c'est la campagne dont #160 porte les valeurs | `missing-scope-seeds`, `incomplete` |
| `scope.conversations_per_task` | les conversations autorisées pour une tâche | #157 : « protocole d'une conversation par tâche sans retry » ; #154 | une seconde conversation est un retry, donc une autre unité d'apprentissage | `missing-scope-conversations_per_task`, `incomplete` |
| `scope.order` | l'ordre d'exécution figé, une cellule `{arm, repository, seed}` par ligne | #157 : « ordre figé » | l'ordre est une donnée exécutable : un lanceur le compare, il ne le réinvente pas | `missing-scope-order`, `incomplete` |

`observations.first_at` n'est pas requis : c'est la date de la première observation déjà
existante, `null` quand il n'y en a aucune. Elle ne sert qu'à une chose, comparer : un seuil gelé
le jour même ou après cette date est refusé.

## Les règles

Une règle lit plus d'un champ. Chacune produit un code stable, que la sortie du contrôleur et un
lecteur grep de la même façon, et trace à une phrase de #151 de la même manière que les champs.

| code | verdict | ce qui le déclenche | source #151 |
|---|---|---|---|
| `bad-cap` | `refused` | le plafond est enregistré mais n'est pas un nombre fini strictement positif | « le plafond de consommation » ; hors périmètre : « Dépense illimitée » |
| `bad-estimate` | `refused` | l'estimation n'est pas un nombre de courses entier strictement positif, ou la consommation estimée n'est pas un nombre fini strictement positif | #157 : « une estimation de consommation » |
| `scope-not-four-arms` | `refused` | `scope.arms` n'est pas exactement les quatre bras, dans l'ordre de comparaison | #157 : « quatre bras » ; #74 |
| `scope-not-seed-zero` | `refused` | `scope.seeds` n'est pas exactement `[0]` | #157 : « seed 0 » |
| `scope-not-one-conversation` | `refused` | `scope.conversations_per_task` n'est pas exactement `1` | #157 : « protocole d'une conversation par tâche sans retry » ; #154 |
| `scope-order-mismatch` | `refused` | l'ordre figé n'exécute pas exactement les cellules que le périmètre déclare, dans cet ordre | #157 : « ordre figé » |
| `threshold-without-method` | `inconsistent` | `analysis.resolution_margin` ou `analysis.avoided_work_gain` fixe un seuil sans `analysis.method` | Analyse prédéfinie : « les seuils **et** la méthode d'analyse », à proposer ensemble |
| `threshold-freeze-unreadable` | `refused` | `analysis.frozen_at` — ou `observations.first_at` — n'est pas une date ISO-8601 lisible : le gel ne peut être démontré antérieur à quoi que ce soit | « Ne pas décider ces seuils après observation des résultats » ; « puis les figer après validation » |
| `threshold-recorded-after-observations` | `refused` | `analysis.frozen_at` est lisible mais n'est pas strictement antérieur à `observations.first_at`, ou aucun gel n'est enregistré alors que des observations existent | « Ne pas décider ces seuils après observation des résultats » |
| `reference-control-changed` | `refused` | `digest_unchanged` ou `prompt_unchanged` n'est pas `true` | Référence avant optimisation : « digest et prompt inchangés » |
| `resume-without-versions` | `refused` | la condition de reprise ne cite aucune des versions enregistrées (elles-mêmes, à l'identique) | « Reprise explicitement nommée et refusée en cas d'incompatibilité » |

## Le squelette commité

[`plan.json`](plan.json) contient tous les champs requis, **tous vides**, et rien d'autre que des
faits qu'un lecteur peut vérifier dans cet arbre :

- le workload figé et son manifeste : **277 tâches**, les quatre bras `baseline`, `inject-only`,
  `code-memory-only`, `code-memory-microskills`, les seeds 0/1/2, pointant sur
  [`te-workload-136/manifest.json`](../te-workload-136/manifest.json) — d'où ces valeurs sont lues ;
- le plafond global de **50 USD** du volet stock chaud (#107), avec ses deux sources citées mot
  pour mot : c'est un plafond existant, pas le plafond de ce plan. `cap.amount_usd` reste `null` :
  le plafond propre à l'exécution à venir est une décision du mainteneur.

Sur ce squelette, le contrôleur rend **`refused`** et non `incomplete` : trois valeurs manquent
d'une façon que la spec refuse (plafond, condition de reprise, contrôle de référence), et un refus
l'emporte sur un manque. Un squelette n'est pas une candidature ; `refused` signifie ici « ce
document n'autorise rien », exactement comme `incomplete` le ferait.

Aucun fournisseur, aucun modèle, aucun dépôt et aucun seuil n'y sont écrits, pas même à titre
d'exemple : un exemple recopié devient une valeur.

## Raccordement — fait par #157

**Les trois points d'entrée consultent ce plan.** `run_experiment.load_runner` l'appelle avant
de créer ou d'importer un runner, `sweep_plan.py` avant d'énumérer une cellule de campagne, et
`main_sweep.sh` avant la première cellule : un plan absent, incomplet, incohérent ou refusé
arrête l'exécution, et il l'arrête **avant** toute dépense. Le mode développement de #157 n'en
dépend pas — il est annoncé, marqué et exclu des agrégats officiels, il n'est pas autorisé par
ce document.

Le verdict répond à « ce document est-il un plan ? ». `conforms()` répond à la seconde moitié
de l'exigence de #157, « l'exécution correspond-elle au périmètre et aux versions réellement
validés ? » : les bras, les seeds, le dépôt pilote, la règle de conversation et l'état du
plugin de la voie visée — une version, ou `absent` sur la voie historique de #154 — sont
comparés au périmètre et aux versions du document. Un sous-ensemble du périmètre est
dedans — un lanceur peut ne faire tourner que deux des quatre bras — et un fait hors
périmètre est un refus, pas un avertissement.

```bash
# le verdict seul
PYTHONPATH=experiments:. python -m te_harness.campaign_plan

# le verdict et la conformité d'une exécution précise
# (`--plugin` est l'état du plugin de la VOIE : `unset` = mesurer ce checkout,
#  `absent` = la voie historique de #154, qui n'en installe aucun)
PYTHONPATH=experiments:. python -m te_harness.campaign_plan \
    --arms baseline inject-only code-memory-only code-memory-microskills \
    --seeds 0 --repository example/project --conversations 1 --plugin unset
```

Les codes de sortie ne changent pas (`0` approuvé et conforme, `1` n'autorise rien — verdict
ou périmètre, `2` pas un plan), et le refus nomme sa raison : `plan-malformed`,
`plan-incomplete`, `plan-inconsistent`, `plan-refused`, `plan-scope-mismatch`.

**Un verdict de complétude n'est pas un accord humain.** `approved` dit que le document ne se
contredit pas et que l'exécution demandée tient dans son périmètre ; l'accord et les valeurs du
pilote restent ceux de #160.

## Vérifier

```bash
python -m pytest experiments/tests/test_campaign_plan.py
```

Aucun Docker, aucun réseau, aucune clé : la suite est hors ligne par construction. Elle vérifie
chaque règle par le champ qui la déclenche, que

- chaque champ de la table `FIELDS` est requis ;
- chaque code de la table `CHECKS` est atteignable ;
- le contrôleur n'importe que la bibliothèque standard et ne touche ni `now`, ni `today`, ni
  `environ` ;
- le squelette n'invente rien et que chaque fait qu'il cite se lit bien dans le fichier qu'il
  nomme ;
- cette page nomme chaque champ, chaque code et les quatre verdicts.

Les valeurs de ce plan sont à déterminer par le mainteneur lors de leur validation ; la spec ne
les fournit pas, et ce paquet ne les suppose pas davantage.
