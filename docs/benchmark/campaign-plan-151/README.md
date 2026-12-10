# Plan préalable à toute exécution réelle — squelette et contrôleur (#151)

Statut : **squelette commité, aucune valeur décidée.** Ce paquet ne contient ni fournisseur, ni
modèle, ni dépôt pilote, ni seuil : les valeurs sont à déterminer par le mainteneur, et
la spec ne les fournit pas. **Aucun appel modèle payant n'est autorisé par ce paquet.**

Le [plan](plan.json) est le document à remplir et à valider avant la première exécution réelle.
Le contrôleur `te_harness.campaign_plan` le lit et rend un verdict nommé.
**Le lanceur ne consulte pas encore ce plan** ; le raccordement est la prochaine étape libre,
**hors périmètre de ce ticket** (voir [Raccordement](#raccordement--hors-périmètre)).

## Pourquoi ce paquet existe

Le dernier paragraphe de #151 nomme un livrable préalable à toute exécution réelle : un plan
chiffré désignant le dépôt pilote, le fournisseur et le modèle effectifs, leurs versions, les
paramètres de génération et de tentative, les seuils et la méthode d'analyse, le plafond de
consommation et les conditions d'arrêt/reprise. Le même paragraphe conclut que la publication de
la spec n'autorise aucun appel modèle payant.

Une phrase de spécification n'empêche rien. `te_harness/campaign_plan.py` transforme ce
paragraphe en verdict exécutable : il lit un document, et répond à une seule question — **l'exécution
que ce document décrit peut-elle dépenser de l'argent ?** Aucune valeur n'est devinée : un champ
vide reste vide, et un plan incomplet **n'autorise rien**.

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
| `refused` | le document porte une prétention sur laquelle la campagne ne peut pas partir : plafond absent ou nul, aucun contrôle de référence, reprise non nommée, seuil enregistré après des observations | non — n'autorise rien |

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

Chaque ligne est une entrée de la table `FIELDS` du module : le champ, ce qu'il désigne, pourquoi
il doit être figé **avant le premier appel réel**, et ce que le contrôleur rend quand il manque.
Un champ nul, vide ou resté en brouillon produit le code indiqué, avec le verdict indiqué.

| champ | ce que c'est | pourquoi le figer avant le premier appel | s'il manque |
|---|---|---|---|
| `_status` | l'état que le document se donne | qu'un lecteur sache si le plan est un brouillon ou une validation | `missing-_status`, `incomplete` |
| `pilot.repository` | le dépôt pilote complet, `owner/name` | c'est lui qui qualifie la consommation et le fonctionnement réels ; le choisir après les résultats revient à choisir un résultat | `missing-pilot-repository`, `incomplete` |
| `effective.provider` | le fournisseur qui répond réellement | un coût fournisseur ne se déduit pas d'un provider scripté ; le nom doit précéder la dépense | `missing-effective-provider`, `incomplete` |
| `effective.model` | le modèle effectif | deux modèles, deux campagnes : le nom ne se change pas en cours de route | `missing-effective-model`, `incomplete` |
| `versions.plugin` | la version du plugin TokenEconomizer | une mesure vaut pour une version ; sans elle, aucune reprise n'est comparable | `missing-versions-plugin`, `incomplete` |
| `versions.cli` | la version de l'agent (CLI) | même raison : l'agent est une variable de l'expérience, pas un décor | `missing-versions-cli`, `incomplete` |
| `versions.model` | la révision du modèle | un identifiant de modèle n'est pas une révision ; la reprise compare des révisions | `missing-versions-model`, `incomplete` |
| `versions.provider_revision` | la révision côté fournisseur | le fournisseur peut servir un autre état sous le même nom | `missing-versions-provider_revision`, `incomplete` |
| `versions.image_digests` | les digests des images utilisées | un tag se déplace, un digest non : c'est ce qui rend l'image attestable | `missing-versions-image_digests`, `incomplete` |
| `parameters.generation` | les paramètres de génération (température, tokens, …) | ce sont les conditions de comparaison entre bras | `missing-parameters-generation`, `incomplete` |
| `parameters.attempt` | les paramètres de tentative (nombre, règles de relance) | une tentative de plus change le travail mesuré et le coût | `missing-parameters-attempt`, `incomplete` |
| `analysis.resolution_margin` | la marge de dégradation acceptable en résolution | #151 la veut fixée **avant** les appels réels ; décidée après, elle décrit les résultats au lieu de les juger | `missing-analysis-resolution_margin`, `incomplete` |
| `analysis.avoided_work_gain` | le gain de travail évité recherché | même raison : c'est la seconde mesure de succès, pas une lecture d'après coup | `missing-analysis-avoided_work_gain`, `incomplete` |
| `analysis.method` | la méthode d'analyse (appariement, intervalle, juge à l'aveugle) | un seuil sans méthode ne s'interprète pas, donc ne se fige pas | `missing-analysis-method`, `incomplete` |
| `analysis.frozen_at` | la date de gel des seuils et de la méthode, ISO 8601 | c'est la preuve que le gel précède les observations ; sans date, le gel n'est pas démontrable | `missing-analysis-frozen_at`, `incomplete` |
| `cap.amount_usd` | le plafond de consommation de cette exécution, en USD | #151 met la dépense illimitée hors périmètre ; un plafond absent n'est pas un plafond à zéro | `no-cap`, **`refused`** |
| `stop.conditions` | les conditions d'arrêt | un arrêt décidé en cours de route est une décision prise sur les résultats | `missing-stop-conditions`, `incomplete` |
| `resume.condition` | la condition de reprise, nommant les versions compatibles | une reprise non nommée mélange deux exécutions indépendantes (ADR-0006) | `no-resume-condition`, **`refused`** |
| `reference_control.description` | ce que le contrôle de référence maintient constant | #151 mesure l'existant, digest et prompt inchangés, avant toute variante | `no-reference-control`, **`refused`** |
| `reference_control.digest_unchanged` | le digest de référence est inchangé (`true`) | si le digest bouge, on ne mesure plus la référence | `no-reference-control`, **`refused`** |
| `reference_control.prompt_unchanged` | le prompt de référence est inchangé (`true`) | si le prompt bouge, la référence devient une variante | `no-reference-control`, **`refused`** |

`observations.first_at` n'est pas requis : c'est la date de la première observation déjà
existante, `null` quand il n'y en a aucune. Elle ne sert qu'à une chose, comparer : un seuil gelé
le jour même ou après cette date est refusé.

## Les règles

Une règle lit plus d'un champ. Chacune produit un code stable, que la sortie du contrôleur et un
lecteur grep de la même façon.

| code | verdict | ce qui le déclenche |
|---|---|---|
| `bad-cap` | `refused` | le plafond est enregistré mais n'est pas un nombre, ou n'est pas strictement positif |
| `threshold-without-method` | `inconsistent` | `analysis.resolution_margin` ou `analysis.avoided_work_gain` fixe un seuil sans `analysis.method` |
| `threshold-recorded-after-observations` | `refused` | `analysis.frozen_at` n'est pas strictement antérieur à `observations.first_at`, ou n'est pas une date lisible alors que des observations existent |
| `reference-control-changed` | `refused` | `digest_unchanged` ou `prompt_unchanged` n'est pas `true` |
| `resume-without-versions` | `refused` | la condition de reprise ne cite aucune des versions enregistrées (elles-mêmes, à l'identique) |

## Le squelette commité

[`plan.json`](plan.json) contient tous les champs requis, **tous vides**, et rien d'autre que des
faits qu'un lecteur peut vérifier dans cet arbre :

- le workload figé et son manifeste : **277 tâches**, les quatre bras `baseline`, `inject-only`,
  `knowledge-only`, `knowledge-microskills`, les seeds 0/1/2, pointant sur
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

## Raccordement — hors périmètre

**Le lanceur ne consulte pas encore ce plan** ; le raccordement est la prochaine étape libre,
**hors périmètre de ce ticket**. La couture existe déjà — `te_bench.qualification` refuse une voie non
qualifiée à ses quatre points de passage — et la modifier maintenant aurait changé une garde
existante sans décision. En attendant, ce contrôle tourne quand une personne le lance, et
`approved` ici est un fait sur un document, pas une permission accordée par un lanceur.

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
